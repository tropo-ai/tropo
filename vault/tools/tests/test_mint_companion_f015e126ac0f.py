"""f015e126ac0f — a visible mint companion is not judged by the scope it mints.

The release builder's Step 10.0 reads every packed governed file's OWN `extraction_scope`. A mint
template such as `vault/capsules/templates/person.template.md` states `argo-private` as the
DEFAULT of the person record it mints, so the step read that line as the template's own scope
and refused the build (the B1 candidate build died on exactly this).

Argus A209's ruling: cure by ROLE, never by name or directory. A file is a visible mint companion
when the source tree's mint registry binds its Studio-relative path AND its sha256 equals the
hash that row records. Such a file is not judged by its own scope; the ship list decides whether
it ships, as before. Everything else is judged exactly as before: an unbound file in the templates
directory, a private record at a template-like path, a bound template whose bytes changed, the
bound bytes at another path, a symlink at or above the bound path, an unreadable source. The
registry is read from the tree whose bytes are packed, never the running Studio's, and through
its one reader (template_leg.load_mint_registry). When it cannot be loaded (missing, stale,
unreadable) nothing is a companion, and Step 10.0 says why (Argus's amendment, relayed by T108).

A row binds a path only when the path lies under the mint template home, vault/capsules/templates
(Argus A209's ruling on phase 2's residual): a registry edited by hand to bind a real private
record at its exact sha256 binds nothing. The classifier's home is pinned equal to template_leg's,
the home registry generation enforces.

    cd vault/tools && python3 -m unittest tests.test_mint_companion_f015e126ac0f -v

WHAT TURNS EACH TEST RED (tests/mutate_mint_companion_f015e126ac0f.py --all):
  the old classifier restored -> a bound private-default template refuses the build again;
  a directory exemption -> the decoy and the unbound template pack; the sha check dropped -> an
  edited template packs; the path check dropped -> the bound bytes pack at any path; the
  symlink checks dropped -> a link at or above the bound path packs; the running Studio's
  registry read -> the source tree no longer decides; the registry failure unsaid -> the
  refusal hides its cause; the index surviving a re-arm -> one build reads another's registry;
  the home test dropped -> a row binds a private record anywhere; the home compared without its
  separator -> a directory named like the home binds; the home constant drifting from
  template_leg's -> the two homes differ.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

CLASSIFIER = TOOLS / "lib" / "mint_companion.py"

builder = ship_verdict = template_leg = None


def setUpModule():
    """The builder loads here, not at import: a release box collects every shipped test module
    in-box (Step 10b), and collecting this one must not run the build's own module code."""
    global builder, ship_verdict, template_leg
    spec = importlib.util.spec_from_file_location("mint_companion_f015e126ac0f_builder",
                                                  TOOLS / "tropo-build-release.py")
    builder = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = builder
    spec.loader.exec_module(builder)
    ship_verdict = sys.modules["lib.ship_verdict"]
    template_leg = builder._load_vault_lib("mint_companion_f015e126ac0f_template_leg",
                                           "template_leg.py")


TEMPLATES = "vault/capsules/templates"
PERSON_TEMPLATE = f"{TEMPLATES}/person.template.md"
PERSON_CAPSULE = "vault/capsules/tropo-person.capsule.md"
REGISTRY = "vault/capsules/mint-registry.json"
#: A real capsule and its companion, copied from this Studio: the fixture's registry binds them.
NOTE = ("vault/capsules/tropo-note.capsule.md", f"{TEMPLATES}/note.template.md")
COMPANION_LINE = "visible mint companion(s)"
UNLOADED_LINE = "NO MINT COMPANION RECOGNISED"

#: A person-like template: its frontmatter states argo-private, the default of what it mints.
PRIVATE_DEFAULT = "extraction_scope: argo-private   # records about people are private by default\n"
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
    "---\n\n# <<MINT:title>>\n\n## Who\n<!-- REQUIRED: who this person is -->\n"
)
#: Another private-default template, with bytes of its own.
INTERACTION_SCAFFOLD = PERSON_SCAFFOLD.replace("type: person", "type: interaction")
#: A directory whose name begins with the home's and which is not under it.
HOME_SIBLING = "vault/capsules/templates-evil/interaction.template.md"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def record(uid: str, type_name: str, scope_lines: str) -> str:
    return f"---\nuid: {uid}\ntype: {type_name}\n{scope_lines}---\n\n# body\n"


def capsule(type_name: str, *, mode: str, template: str, digest: str) -> str:
    # status: locked, as every real minting capsule declares: since the Studio-types draft gate
    # (f015219a69e7 AC1 (c)) a tropo- capsule's mode holds only at locked or active, and a
    # fixture without a status mints nothing and binds no companion (argus-a212's types gate).
    lines = ["---", "uid: 'f015e126c001'", "type: capsule-definition", f"name: {type_name}",
             "version: '1.0'", "status: locked", f"mint_mode: {mode}"]
    if mode != "disabled":
        lines += [f"mint_template: {template}", "mint_template_version: '1.0'",
                  f"mint_template_sha256: '{digest}'", "mint_output_home: vault/files"]
    lines += ["extraction_scope: ship", "---", "", f"# {type_name} - Capsule Definition (fixture)", ""]
    return "\n".join(lines)


def studio(root: Path, *, person: str = PERSON_SCAFFOLD, person_mode: str = "human",
           registry: bool = True) -> None:
    """A source tree holding the note capsule and template (real), a person-like capsule and its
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


_ABSENT = object()


def _put_back(name, old):
    if old is _ABSENT:
        if hasattr(builder, name):
            delattr(builder, name)
    else:
        setattr(builder, name, old)


class _Fixture(unittest.TestCase):
    """A source tree, a box, and the real verdict gate armed over them: vault/capsules and
    vault/files ship wholesale. No named allowance is set: nothing here passes by one."""

    KEPT = ("SHIP_RESOLVER", "SHIP_CENSUS", "PACKED_SCOPES", "DRY_RUN", "PACKED_PRIVATE_ALLOWED",
            "PACKED_PRIVATE_ALLOWANCE", "PACKED_COMPANIONS", "_COMPANION_INDEXES")

    def setUp(self):
        for name in self.KEPT:
            self.addCleanup(_put_back, name, getattr(builder, name, _ABSENT))
        builder.DRY_RUN = False
        builder.PACKED_PRIVATE_ALLOWED, builder.PACKED_PRIVATE_ALLOWANCE = frozenset(), ""
        self.work = Path(tempfile.mkdtemp(prefix="mint-companion-f015e126ac0f-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.source, self.box = self.work / "source", self.work / "box"
        self.box.mkdir()
        studio(self.source)

    def arm(self):
        resolver = ship_verdict.ShipVerdictResolver.from_sources(manifest_rows=[
            ("vault/capsules/", ship_verdict.SHIP_AS_IS, None),
            ("vault/files/", ship_verdict.SHIP_AS_IS, None),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            builder.init_ship_verdicts(self.source, resolver=resolver)

    def write(self, rel: str, data) -> Path:
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def ship(self, rel: str) -> Path:
        """Copy `rel` from the source tree into the box through copy_file, the chokepoint."""
        dst = self.box / rel
        builder.copy_file(str(self.source / rel), str(dst), source_tree=str(self.source))
        self.assertTrue(dst.is_file(), f"fixture premise: the gate ships {rel}")
        return dst

    def refuse(self):
        """(exit code or None, what Step 10.0 printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                builder.refuse_private_records_packed(str(self.box))
            except SystemExit as stop:
                return stop.code, out.getvalue()
        return None, out.getvalue()

    def companion_line(self, out: str) -> str:
        lines = [line for line in out.splitlines() if COMPANION_LINE in line]
        self.assertEqual(len(lines), 1, f"Step 10.0 names its companions in one line:\n{out}")
        return lines[0]

    def assert_refused(self, *rels: str) -> str:
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        refusal = out.split("Build REFUSED", 1)[-1]
        for rel in rels:
            self.assertIn(f"    - {rel} (source ", refusal, f"{rel} is refused by name")
            for line in out.splitlines():
                if COMPANION_LINE in line:
                    self.assertNotIn(rel, line, f"{rel} is never named a companion")
        return out


class ABoundCompanionPasses(_Fixture):
    """Cases a and b: the bound, sha-matching private-default template packs and is named, and
    what it mints is still private."""

    def test_a_bound_sha_matching_private_default_template_packs_and_is_named(self):
        self.arm()
        self.ship(PERSON_CAPSULE)
        self.ship(PERSON_TEMPLATE)
        code, out = self.refuse()
        self.assertIsNone(code, out)
        line = self.companion_line(out)
        self.assertIn("NOT JUDGED BY ITS OWN SCOPE, 1 visible mint companion(s)", line)
        self.assertTrue(line.endswith(f": {PERSON_TEMPLATE}"), line)
        # The clean line keeps its wording: the capsule was read at source, the template was not.
        self.assertIn("✓ no argo-private record packed (1 governed record(s) read at source, "
                      "0 argo-reference outside vault/files)", out)
        self.assertNotIn(UNLOADED_LINE, out)

    def test_minting_from_the_packed_companion_still_mints_a_private_person(self):
        """Case b: the box's template, loaded through template_leg and stamped, states
        argo-private, and that instance, packed, is judged by its own scope and refused."""
        self.arm()
        for rel in (*NOTE, PERSON_CAPSULE, PERSON_TEMPLATE, REGISTRY):
            self.ship(rel)
        code, out = self.refuse()
        self.assertIsNone(code, out)
        (self.box / "vault" / "files").mkdir(parents=True, exist_ok=True)
        leg = template_leg.load_mint_template(self.box, "person")
        text = template_leg.stamp(leg, uid="f015e126ac01", date="2026-10-06",
                                  author="fixture-author", activation_uid=None,
                                  title="A Fixture Person")
        self.assertRegex(text, r"(?m)^extraction_scope: argo-private\b")
        minted = "vault/files/f015e126ac01.md"
        self.write(minted, text)
        self.ship(minted)
        out = self.assert_refused(minted)
        self.assertIn(f"{minted} (source {minted}: extraction_scope argo-private", out)

    def test_a_companion_stating_its_scope_twice_is_still_refused_by_the_strip(self):
        """Case f: Step 10.0 does not judge a companion's scope, and Step 10's strip still
        refuses a block that states extraction_scope twice, wherever it sits."""
        two = PERSON_SCAFFOLD.replace(PRIVATE_DEFAULT, "extraction_scope: argo-private\n"
                                                       "extraction_scope: ship\n")
        studio(self.source, person=two)
        self.arm()
        for rel in (*NOTE, PERSON_CAPSULE, PERSON_TEMPLATE, REGISTRY):
            self.ship(rel)
        (self.box / "vault" / "files").mkdir(parents=True, exist_ok=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as stop:
            builder.step_10_sanitize_argo_identity(str(self.box))
        self.assertEqual(stop.exception.code, 1, out.getvalue())
        self.assertIn(PERSON_TEMPLATE, self.companion_line(out.getvalue()))
        self.assertIn("more than once", out.getvalue())
        self.assertIn(PERSON_TEMPLATE, out.getvalue().split("more than once", 1)[-1])
        self.assertEqual((self.box / PERSON_TEMPLATE).read_text(encoding="utf-8"), two)


class EverythingElseIsJudgedAsBefore(_Fixture):
    """Case c: paired negatives, each refused. Where the registry must already be read for the
    case to reach the classifier (a file changed or swapped after the build read the registry),
    the test packs the capsule first; the file is judged by what it is when it is packed."""

    def read_registry_first(self):
        self.arm()
        self.ship(PERSON_CAPSULE)

    def test_a_private_person_record_at_a_template_like_path_is_refused(self):
        decoy = f"{TEMPLATES}/decoy.template.md"
        self.write(decoy, record("f015e126d001", "person", "extraction_scope: argo-private\n"))
        self.arm()
        self.ship(decoy)
        self.assert_refused(decoy)

    def test_an_unbound_template_in_the_templates_directory_is_refused(self):
        orphan = f"{TEMPLATES}/orphan.template.md"
        self.write(orphan, PERSON_SCAFFOLD.replace("type: person", "type: orphan"))
        self.arm()
        self.ship(orphan)
        self.assert_refused(orphan)

    def test_a_bound_template_edited_after_its_hash_was_recorded_is_refused(self):
        self.read_registry_first()
        path = self.source / PERSON_TEMPLATE
        path.write_bytes(path.read_bytes() + b"\nEdited after the registry recorded its hash.\n")
        self.ship(PERSON_TEMPLATE)
        self.assert_refused(PERSON_TEMPLATE)

    def test_the_bound_bytes_at_another_path_are_refused(self):
        same = (self.source / PERSON_TEMPLATE).read_bytes()
        elsewhere = (f"{TEMPLATES}/person-copy.template.md", "vault/files/f015e126d002.md")
        for rel in elsewhere:
            self.write(rel, same)
        self.arm()
        for rel in elsewhere:
            self.ship(rel)
        self.assert_refused(*elsewhere)

    def test_a_symlink_at_the_bound_path_to_a_private_record_with_its_bytes_is_refused(self):
        self.read_registry_first()
        template = self.source / PERSON_TEMPLATE
        target = self.write("vault/files/f015e126d003.md", template.read_bytes())
        template.unlink()
        template.symlink_to(target)
        self.ship(PERSON_TEMPLATE)
        self.assert_refused(PERSON_TEMPLATE)

    def test_a_symlinked_directory_above_the_bound_path_is_refused(self):
        self.read_registry_first()
        templates = self.source / TEMPLATES
        moved = self.source / "vault" / "capsules" / "templates-elsewhere"
        templates.rename(moved)
        templates.symlink_to(moved, target_is_directory=True)
        self.ship(PERSON_TEMPLATE)
        self.assert_refused(PERSON_TEMPLATE)

    def test_an_unreadable_bound_template_is_refused_as_unreadable(self):
        """A dry run, so the copy never reads the bytes the classifier could not."""
        if os.geteuid() == 0:
            self.skipTest("root reads a mode-000 file")
        self.arm()
        builder.DRY_RUN = True
        builder.copy_file(str(self.source / PERSON_CAPSULE), str(self.box / PERSON_CAPSULE),
                          dry_run=True, source_tree=str(self.source))
        src = self.source / PERSON_TEMPLATE
        os.chmod(src, 0)
        self.addCleanup(os.chmod, src, 0o644)
        self.assertFalse(os.access(src, os.R_OK), "fixture premise: the source cannot be read")
        builder.copy_file(str(src), str(self.box / PERSON_TEMPLATE), dry_run=True,
                          source_tree=str(self.source))
        out = self.assert_refused(PERSON_TEMPLATE)
        self.assertIn("cannot be read (PermissionError)", out)


class ARegistryThatCannotBeLoadedBindsNothing(_Fixture):
    """Case d: missing, stale or unreadable, the template is judged as before (refused), and
    Step 10.0 names why no companion was recognised, quoting the load error."""

    def refused_because(self, reason: str):
        self.arm()
        self.ship(PERSON_TEMPLATE)
        out = self.assert_refused(PERSON_TEMPLATE)
        lines = [line for line in out.splitlines() if UNLOADED_LINE in line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn(reason, lines[0])

    def test_a_missing_registry_binds_nothing_and_says_so(self):
        (self.source / REGISTRY).unlink()
        self.refused_because("mint registry is missing at vault/capsules/mint-registry.json")

    def test_a_stale_registry_binds_nothing_and_says_so(self):
        """Stale by ANOTHER capsule: the person row is still accurate, and a reader that skipped
        the registry's byte-current proof would bind it."""
        note_capsule = self.source / NOTE[0]
        note_capsule.write_bytes(note_capsule.read_bytes() + b"\nA line the registry predates.\n")
        self.refused_because("is stale; regenerate it")

    def test_an_unreadable_registry_binds_nothing_and_says_so(self):
        (self.source / REGISTRY).write_text("{not json", encoding="utf-8")
        self.refused_because("is unreadable")

    def test_a_disabled_row_binds_nothing(self):
        studio(self.source, person_mode="disabled")
        self.arm()
        self.ship(PERSON_TEMPLATE)
        out = self.assert_refused(PERSON_TEMPLATE)
        self.assertNotIn(UNLOADED_LINE, out, "the registry loaded; it binds nothing here")


class TheSourceTreesRegistryDecides(_Fixture):
    """Case e: the tree whose bytes are packed decides, never the running Studio."""

    def running_studio(self, **kwargs) -> Path:
        running = self.work / "running"
        studio(running, **kwargs)
        return running

    def as_the_running_studio(self, running: Path):
        stack = contextlib.ExitStack()
        stack.enter_context(patch.object(builder.tropo_roots, "STUDIO_ROOT", running))
        stack.enter_context(patch.object(builder.tropo_roots, "VAULT_DIR", running / "vault"))
        return stack

    def test_the_source_trees_binding_decides(self):
        """The running Studio binds the same path at another hash; the source's binding packs."""
        running = self.running_studio(person=PERSON_SCAFFOLD + "\nThe running Studio's edition.\n")
        self.arm()
        with self.as_the_running_studio(running):
            self.ship(PERSON_TEMPLATE)
            code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assertIn(PERSON_TEMPLATE, self.companion_line(out))

    def test_a_binding_only_the_running_studio_has_binds_nothing(self):
        """The running Studio binds these very bytes; the source tree's registry does not."""
        running = self.running_studio()
        studio(self.source, person_mode="disabled")
        self.arm()
        with self.as_the_running_studio(running):
            self.ship(PERSON_TEMPLATE)
            self.assert_refused(PERSON_TEMPLATE)

    def test_re_arming_reads_the_registry_again(self):
        """No index survives the next arming: the same root, rebound, is read afresh."""
        self.arm()
        self.ship(PERSON_TEMPLATE)
        code, out = self.refuse()
        self.assertIsNone(code, out)
        studio(self.source, person_mode="disabled")
        self.arm()
        self.ship(PERSON_TEMPLATE)
        self.assert_refused(PERSON_TEMPLATE)


class ARowBindsOnlyInTheMintTemplateHome(_Fixture):
    """Argus A209's ruling on phase 2's residual: a registry row binds its path only when the
    path lies under the mint template home, vault/capsules/templates, the home registry
    GENERATION already enforces (template_leg.MINT_TEMPLATE_HOME_REL). It is not a directory
    exemption: a file in the home that no row binds, or whose bytes differ, is judged as before
    (EverythingElseIsJudgedAsBefore). The home only narrows what a row can bind.

    Step 10.0 reads its rows through template_leg.load_mint_registry, whose byte-current proof
    re-derives every row from the capsules, and generation refuses a template outside the home.
    So a hand-edited registry never reaches the classifier there; the last test pins that layer.
    The others edit the source registry by hand and hand its rows to the classifier through the
    one reader with the byte-current proof taken out, which is all the box harness has. The
    classifier itself must then refuse to let such a row bind."""

    RECORD = "vault/files/f015e126d010.md"
    #: A real private person record, as a mint of the person type writes it to vault/files.
    PRIVATE_PERSON = record("f015e126d010", "person", "extraction_scope: argo-private\n")

    def hand_bind(self, *rels: str) -> None:
        """Edit the source registry by hand: one more enabled row per path, binding the path at
        the sha256 of its bytes."""
        registry = self.source / REGISTRY
        value = json.loads(registry.read_text(encoding="utf-8"))
        for rel in rels:
            value["types"].append({
                "type": "hand-bound-" + rel.replace("/", "-"), "mint_mode": "human",
                "mint_template": rel,
                "mint_template_sha256": sha256((self.source / rel).read_bytes())})
        registry.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    @contextlib.contextmanager
    def without_the_byte_current_proof(self):
        """The builder's template_leg, loaded as _companion_index loads it, reads the registry
        through its one reader and proves nothing current: the rows a hand-edited registry holds
        reach the classifier as they are."""
        real = builder._load_vault_lib

        def load(name, file_name):
            module = real(name, file_name)
            if file_name == "template_leg.py":
                module.load_mint_registry = (
                    lambda root: module._registry_rows.read_registry(root)[0])
            return module

        with patch.object(builder, "_load_vault_lib", load):
            yield

    def pack_by_hand_bound_rows(self, rel: str, data: str) -> None:
        """Write `rel`, bind it by hand, and pack it with the bound person template, the rows
        reaching the classifier with no byte-current proof."""
        self.write(rel, data)
        self.hand_bind(rel)
        self.arm()
        with self.without_the_byte_current_proof():
            self.ship(rel)
            self.ship(PERSON_TEMPLATE)

    def assert_the_rows_were_read(self, out: str) -> None:
        self.assertNotIn(UNLOADED_LINE, out,
                         "fixture premise: the hand-edited rows reached the classifier")

    def test_a_row_binding_a_private_person_record_outside_the_home_does_not_exempt_it(self):
        self.pack_by_hand_bound_rows(self.RECORD, self.PRIVATE_PERSON)
        out = self.assert_refused(self.RECORD)
        self.assert_the_rows_were_read(out)
        self.assertIn(f"{self.RECORD} (source {self.RECORD}: extraction_scope argo-private", out)
        self.assertTrue(self.companion_line(out).endswith(f": {PERSON_TEMPLATE}"),
                        "the bound template in the home is still a companion")

    def test_a_row_binding_a_file_in_a_directory_named_like_the_home_does_not_exempt_it(self):
        """`vault/capsules/templates-evil/` begins with the home's name and is not under it."""
        self.pack_by_hand_bound_rows(HOME_SIBLING, INTERACTION_SCAFFOLD)
        out = self.assert_refused(HOME_SIBLING)
        self.assert_the_rows_were_read(out)
        self.assertTrue(self.companion_line(out).endswith(f": {PERSON_TEMPLATE}"), out)

    def test_a_row_binding_a_template_inside_the_home_still_exempts_it(self):
        """The paired positive: the same hand-edited row and reader, a path in the home."""
        inside = f"{TEMPLATES}/interaction.template.md"
        self.pack_by_hand_bound_rows(inside, INTERACTION_SCAFFOLD)
        code, out = self.refuse()
        self.assertIsNone(code, out)
        self.assert_the_rows_were_read(out)
        self.assertTrue(self.companion_line(out).endswith(f": {inside}, {PERSON_TEMPLATE}"), out)

    def test_generation_refuses_a_binding_outside_the_home_so_step_10_0_binds_nothing(self):
        """No reader taken apart: the person capsule AND the registry edited by hand to bind the
        private record at its exact sha256. The real reader re-derives the rows from the
        capsules, generation refuses a template outside the home, so the registry binds nothing,
        Step 10.0 says why, and the record is refused. Green before this cure and after it: it
        pins the layer Step 10.0 has and the box harness does not."""
        self.write(self.RECORD, self.PRIVATE_PERSON)
        digest = sha256((self.source / self.RECORD).read_bytes())
        capsule_path = self.source / PERSON_CAPSULE
        capsule_path.write_text(capsule("person", mode="human", template=self.RECORD,
                                        digest=digest), encoding="utf-8")
        registry = self.source / REGISTRY
        value = json.loads(registry.read_text(encoding="utf-8"))
        row = next(row for row in value["types"] if row["type"] == "person")
        row.update(mint_template=self.RECORD, mint_template_sha256=digest,
                   capsule_sha256=sha256(capsule_path.read_bytes()))
        registry.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.arm()
        self.ship(self.RECORD)
        out = self.assert_refused(self.RECORD)
        lines = [line for line in out.splitlines() if UNLOADED_LINE in line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("mint_template must live under vault/capsules/templates", lines[0])


_classifier = None


class TheClassifierIsPureOverRows(unittest.TestCase):
    """lib/mint_companion.py itself: two pure functions over rows a caller already read."""

    def setUp(self):
        global _classifier
        self.assertTrue(CLASSIFIER.is_file(),
                        "lib/mint_companion.py, the visible-mint-companion classifier, is missing")
        if _classifier is None:
            spec = importlib.util.spec_from_file_location("mint_companion_f015e126ac0f", CLASSIFIER)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _classifier = module
        self.mc = _classifier
        self.root = Path(tempfile.mkdtemp(prefix="mint-companion-unit-f015e126ac0f-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.bound = self.root / PERSON_TEMPLATE
        self.bound.parent.mkdir(parents=True)
        self.bound.write_text(PERSON_SCAFFOLD, encoding="utf-8")
        self.digest = sha256(PERSON_SCAFFOLD.encode("utf-8"))
        self.index = {PERSON_TEMPLATE: self.digest}

    def test_the_index_binds_each_enabled_row_by_its_path(self):
        rows = [
            {"type": "person", "mint_mode": "human", "mint_template": PERSON_TEMPLATE,
             "mint_template_sha256": self.digest},
            {"type": "lifecycle", "mint_mode": "system-only",
             "mint_template": f"{TEMPLATES}/lifecycle.template.md", "mint_template_sha256": "b" * 64},
            {"type": "no-hash", "mint_mode": "human", "mint_template": f"{TEMPLATES}/x.template.md",
             "mint_template_sha256": ""},
            {"type": "no-path", "mint_mode": "human", "mint_template_sha256": "c" * 64},
            {"type": "escapes", "mint_mode": "human", "mint_template": "../outside.template.md",
             "mint_template_sha256": "d" * 64},
            {"type": "absolute", "mint_mode": "human", "mint_template": "/vault/a.template.md",
             "mint_template_sha256": "e" * 64},
        ]
        self.assertEqual(self.mc.companion_index(rows), {
            PERSON_TEMPLATE: self.digest, f"{TEMPLATES}/lifecycle.template.md": "b" * 64})

    def test_a_disabled_row_binds_nothing(self):
        rows = [{"type": "person", "mint_mode": "disabled", "mint_template": PERSON_TEMPLATE,
                 "mint_template_sha256": self.digest}]
        self.assertEqual(self.mc.companion_index(rows), {})

    def test_a_path_bound_at_two_hashes_binds_nothing(self):
        rows = [{"mint_mode": "human", "mint_template": PERSON_TEMPLATE, "mint_template_sha256": h}
                for h in (self.digest, "f" * 64)]
        self.assertEqual(self.mc.companion_index(rows), {})

    def test_a_row_outside_the_mint_template_home_binds_nothing(self):
        """Argus A209's ruling on phase 2's residual: a row binds only a path under the home, at
        any depth (generation's own rule). A real private record bound at its exact sha256 is
        the case it exists for: through the index, it is no companion."""
        private = "vault/files/f015e126d006.md"
        (self.root / private).parent.mkdir(parents=True)
        (self.root / private).write_bytes(self.bound.read_bytes())
        outside = (private, "vault/capsules/person.template.md", "vault/person.template.md",
                   "agents/someone/person.template.md", TEMPLATES)
        rows = [{"type": f"outside-{n}", "mint_mode": "human", "mint_template": rel,
                 "mint_template_sha256": self.digest} for n, rel in enumerate(outside)]
        nested = f"{TEMPLATES}/people/interaction.template.md"
        rows += [
            {"type": "person", "mint_mode": "human", "mint_template": PERSON_TEMPLATE,
             "mint_template_sha256": self.digest},
            {"type": "nested", "mint_mode": "system-only", "mint_template": nested,
             "mint_template_sha256": "a" * 64},
        ]
        index = self.mc.companion_index(rows)
        self.assertEqual(index, {PERSON_TEMPLATE: self.digest, nested: "a" * 64})
        self.assertFalse(self.mc.is_visible_mint_companion(self.root, self.root / private, index))
        self.assertTrue(self.mc.is_visible_mint_companion(self.root, self.bound, index))

    def test_a_directory_named_like_the_home_is_outside_it(self):
        rows = [{"type": "sibling", "mint_mode": "human", "mint_template": HOME_SIBLING,
                 "mint_template_sha256": self.digest}]
        self.assertEqual(self.mc.companion_index(rows), {})

    def test_the_home_is_template_legs_home(self):
        """The two cannot drift: generation enforces template_leg's home, and the classifier
        binds only under its own, a plain string, so it stays standard-library only."""
        self.assertEqual(getattr(self.mc, "MINT_TEMPLATE_HOME", None),
                         template_leg.MINT_TEMPLATE_HOME_REL.as_posix())
        self.assertIsInstance(self.mc.MINT_TEMPLATE_HOME, str)

    def test_the_bound_file_at_its_recorded_hash_is_a_companion(self):
        self.assertTrue(self.mc.is_visible_mint_companion(self.root, self.bound, self.index))
        self.assertTrue(self.mc.is_visible_mint_companion(str(self.root), str(self.bound), self.index))

    def test_a_hash_that_differs_is_not_a_companion(self):
        self.assertFalse(self.mc.is_visible_mint_companion(
            self.root, self.bound, {PERSON_TEMPLATE: sha256(b"other bytes")}))

    def test_the_bound_bytes_at_another_path_are_not_a_companion(self):
        other = self.root / "vault" / "files" / "f015e126d004.md"
        other.parent.mkdir(parents=True)
        other.write_bytes(self.bound.read_bytes())
        self.assertFalse(self.mc.is_visible_mint_companion(self.root, other, self.index))

    def test_a_symlink_at_the_bound_path_is_not_a_companion(self):
        target = self.root / "vault" / "files" / "f015e126d005.md"
        target.parent.mkdir(parents=True)
        target.write_bytes(self.bound.read_bytes())
        self.bound.unlink()
        self.bound.symlink_to(target)
        self.assertFalse(self.mc.is_visible_mint_companion(self.root, self.bound, self.index))

    def test_a_symlinked_directory_above_the_bound_path_is_not_a_companion(self):
        templates = self.root / TEMPLATES
        moved = self.root / "elsewhere"
        templates.rename(moved)
        templates.symlink_to(moved, target_is_directory=True)
        self.assertTrue(self.bound.is_file(), "fixture premise: the path still reaches the bytes")
        self.assertFalse(self.mc.is_visible_mint_companion(self.root, self.bound, self.index))

    def test_an_unreadable_file_a_directory_and_a_missing_file_are_not_companions(self):
        self.assertFalse(self.mc.is_visible_mint_companion(self.root, self.root / "nowhere.md",
                                                           {"nowhere.md": self.digest}))
        folder = self.root / "vault" / "folder.template.md"
        folder.mkdir()
        self.assertFalse(self.mc.is_visible_mint_companion(
            self.root, folder, {"vault/folder.template.md": self.digest}))
        if os.geteuid() != 0:
            os.chmod(self.bound, 0)
            self.addCleanup(os.chmod, self.bound, 0o644)
            self.assertFalse(self.mc.is_visible_mint_companion(self.root, self.bound, self.index))

    def test_it_loads_with_the_standard_library_alone(self):
        """The box harness may load it by path (phase 2): isolated mode, no site-packages."""
        probe = ("import importlib.util, sys\n"
                 "spec = importlib.util.spec_from_file_location('mc', sys.argv[1])\n"
                 "module = importlib.util.module_from_spec(spec)\n"
                 "spec.loader.exec_module(module)\n"
                 "assert callable(module.companion_index) and callable(module.is_visible_mint_companion)\n"
                 "print('loaded')\n")
        done = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", probe, str(CLASSIFIER)],
                              cwd=str(self.root), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "loaded"), done.stderr)

    def test_it_parses_no_registry_itself(self):
        """Rows come from template_leg.load_mint_registry; the classifier reads no JSON."""
        tree = ast.parse(CLASSIFIER.read_text(encoding="utf-8"))
        imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                    if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module}
        self.assertNotIn("json", imported)
        self.assertNotIn("yaml", imported)


if __name__ == "__main__":
    unittest.main(verbosity=2)
