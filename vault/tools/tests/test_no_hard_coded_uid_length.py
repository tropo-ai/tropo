"""S5 source acceptance: classified guidance, immutable baseline, named seams.

These are source-repository tests. The fixed pre-sweep commit must be available;
a portable customer Studio does not acquire a runtime git requirement. Frozen
baseline checks apply only while the governing spec is present, locked and
active. Closure/absence explicitly skips them; portable mutation and shape
regressions continue to run.
"""
from __future__ import annotations

import ast
import importlib.util
import functools
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "vault/tools"))
_spec = importlib.util.spec_from_file_location("uid_rule_sweep", ROOT / "vault/tools/scripts/sweep-uid-rules.py")
sweep = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sweep)
from lib import publish_journal, release_gate_inputs, tropo_update_namespace, template_leg
from lib.governed_path import UID_SHAPES, is_governed_uid_shape, resolve_governed_path


def manifest():
    return json.loads((ROOT / sweep.MANIFEST).read_text())


def current_texts():
    return {p: (ROOT/p).read_text() for p in sweep.census_files(ROOT, manifest())}


def source_contract_active(root):
    path = resolve_governed_path("f0152efa4cd6", root, home="vault/files")
    if path is None:
        return False
    fm,_ = sweep.frontmatter(path.read_text())
    return fm.get("status") == "locked" and fm.get("state", "active") == "active"


def active_source_contract(test):
    @functools.wraps(test)
    def scoped(self, *args, **kwargs):
        if not source_contract_active(ROOT):
            self.skipTest("Not applicable: S5 dev-spec is absent or no longer locked/active; "
                          "the one-sweep source baseline is not a customer/runtime freeze")
        return test(self, *args, **kwargs)
    return scoped


def example_exception():
    path = "vault/skills/example.md"
    text = "# Guidance\nExisting 8-hex legacy UIDs remain readable.\n"
    row = {"path":path, "baseline_line":2, "before":text.splitlines(keepends=True)[1],
           "span":sweep.unique_span(text,2), "classification":"authoritative_explanation",
           "reason":"Truthful legacy explanation in an isolated fixture."}
    return {"candidates":[row],"companions":[]}, {path:text}, row


def assignment_names(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


class GuidanceRows(unittest.TestCase):
    @active_source_contract
    def test_classified_current_census_and_reported_scope_issues(self):
        data = manifest()
        sweep.validate_manifest(ROOT, data)
        result = sweep.census(ROOT, data)
        sweep.report([], result)
        issues = [r for r in result[2] if r["classification"] == "protected_live_rule"]
        self.assertEqual(len(issues), sum(r["classification"] == "protected_live_rule" for r in data["candidates"]))
        for row in issues:
            self.assertTrue(row["followup"])
            self.assertTrue(row["issue"])

    def test_new_uid_width_or_hand_mint_instruction_fails_with_location(self):
        for instruction in (
                "| `uid` | 8-hex | Per core. |", "UID is exactly eight lowercase hex characters",
                "Run openssl rand -hex 4", "Use secrets.token_hex(4)",
                "uid = str(uuid.uuid4())[:8]"):
            with self.subTest(instruction=instruction):
                sources = {}
                path = "vault/templates/.hidden/planted.md"
                sources[path] = "# Scratch\n" + instruction + "\n"
                with self.assertRaisesRegex(sweep.SweepError, r"\.hidden/planted.md:2"):
                    sweep.census(ROOT, {"candidates":[],"companions":[]}, sources)

    def test_changed_missing_and_duplicated_exceptions_expire(self):
        data, original, row = example_exception()
        for replacement in ("", row["span"]["text"].replace("8-hex", "legacy"), row["span"]["text"]*2):
            sources = dict(original)
            sources[row["path"]] = sources[row["path"]].replace(row["span"]["text"], replacement)
            with self.subTest(replacement=replacement[:40]):
                with self.assertRaisesRegex(sweep.SweepError, "missing, changed or duplicated"):
                    sweep.census(ROOT, data, sources)

    def test_bound_companion_bad_rule_remains_in_the_census(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path="vault/capsules/templates/example.template.md"
            (root/path).parent.mkdir(parents=True)
            (root/path).write_text("uid: <8-hex>\n")
            data={"candidates":[],"companions":[{"path":path}]}
            with self.assertRaisesRegex(sweep.SweepError,re.escape(path)):
                sweep.census(root,data)

    def test_current_line_numbers_follow_insertions(self):
        data, sources, row = example_exception()
        before = sweep.locate_span(sources[row["path"]], row["span"], row["path"])
        sources[row["path"]] = "\n\n" + sources[row["path"]]
        found = sweep.census(ROOT, data, sources)[2]
        changed = next(r for r in found if r.get("baseline_line") == row["baseline_line"] and r["path"] == row["path"])
        self.assertEqual(changed["current_line"], before+2)

    def test_mixed_history_template_and_live_guidance(self):
        path = "vault/capsules/tropo-scratch.capsule.md"
        text = ("---\nuid: abcdefab\n---\n# Capsule\n## Live\nuid: <8-hex>\n"
                "### 7. History\nLegacy 8-hex at the original lock.\n## §Template\n"
                "~~~markdown\n## Changelog\nuid: <8-hex>\n~~~\n"
                "Template instructions stay with the scaffold.\n## Following\nNext section.\n")
        row = {"classification":"editable_guidance", "baseline_line":6,
               "before":"uid: <8-hex>\n", "after":"uid: <uid>\n"}
        result = sweep.transform_prose(text, [row], path)
        protected = sweep.protected_sections(text)
        self.assertEqual([(p["kind"],p["start"],p["end"]) for p in protected],
                         [("history",7,8),("inline_template",9,14)])
        for part in protected:
            self.assertIn(part["text"], result)
        self.assertIn("## Live\nuid: <uid>", result)
        for line in (8,12):
            forbidden = dict(row, baseline_line=line, before=text.splitlines(keepends=True)[line-1])
            with self.assertRaisesRegex(sweep.SweepError, "protected section"):
                sweep.transform_prose(text, [forbidden], path)


class Preservation(unittest.TestCase):
    def test_source_contract_lifetime_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            self.assertFalse(source_contract_active(root))
            path=root/"vault/files/spec-f0152efa4cd6.md"
            path.parent.mkdir(parents=True)
            for status,state,expected in (("locked","active",True),("done","active",False),
                                          ("locked","archived",False)):
                path.write_text(f'---\nuid: "f0152efa4cd6"\ntype: dev-spec\nstatus: {status}\nstate: {state}\n---\n')
                self.assertEqual(source_contract_active(root),expected)

    @active_source_contract
    def test_pinned_baseline_exact_edit_contract_and_allowlist(self):
        data = manifest()
        self.assertRegex(data["baseline_commit"], r"^[0-9a-f]{40}$")
        sweep.preservation(ROOT, data)

    @active_source_contract
    def test_template_companions_resolve_from_baseline_not_registry(self):
        data = manifest()
        found = []
        for path in data["guidance_paths"]:
            if not sweep.CAPSULE.fullmatch(path):
                continue
            fm, _ = sweep.frontmatter(sweep.baseline_bytes(ROOT, data, path).decode())
            if fm.get("mint_template"):
                found.append((path, fm["mint_template"], {k:v for k,v in fm.items() if k.startswith("mint_template")}))
        self.assertEqual(found, [(b["capsule"],b["path"],b["binding"]) for b in data["companions"]])

    @active_source_contract
    def test_inline_template_tamper_fails(self):
        data = manifest()
        section = next(s for s in data["protected_sections"] if s["kind"] == "inline_template")
        path = section["path"]
        body = (ROOT/path).read_text().replace(section["text"], section["text"] + "Tampered template instruction.\n")
        with self.assertRaisesRegex(sweep.SweepError, "differs from pinned baseline"):
            sweep.preservation(ROOT, data, overrides={path:body.encode()}, check_paths=False)

    @active_source_contract
    def test_companion_tamper_with_refreshed_declared_hash_and_registry_fails(self):
        data = manifest()
        binding = data["companions"][0]
        import hashlib
        companion = (ROOT/binding["path"]).read_bytes() + b"\nTampered companion.\n"
        capsule = (ROOT/binding["capsule"]).read_text().replace(
            binding["binding"]["mint_template_sha256"], hashlib.sha256(companion).hexdigest()).encode()
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            shutil.copytree(ROOT/"vault/capsules", scratch/"vault/capsules")
            for capsule_path in (scratch/"vault/capsules").glob("tropo-*.capsule.md"):
                fm,_ = sweep.frontmatter(capsule_path.read_text())
                if fm.get("mint_output_home"):
                    (scratch/fm["mint_output_home"]).mkdir(parents=True,exist_ok=True)
            for entry in data["companions"]:
                target = scratch/entry["path"]
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes((ROOT/entry["path"]).read_bytes())
            (scratch/binding["path"]).write_bytes(companion)
            (scratch/binding["capsule"]).write_bytes(capsule)
            registry = template_leg.build_mint_registry_bytes(scratch)
            (scratch/sweep.REGISTRY).write_bytes(registry)
            self.assertEqual(template_leg.build_mint_registry_bytes(scratch),registry)
        with self.assertRaisesRegex(sweep.SweepError, "differs from pinned baseline"):
            sweep.preservation(ROOT, data, overrides={binding["path"]:companion,
                binding["capsule"]:capsule,sweep.REGISTRY:registry}, check_paths=False)
        # Even with no capsule/hash clue, immutable companion bytes catch it.
        with self.assertRaisesRegex(sweep.SweepError, "differs from pinned baseline"):
            sweep.preservation(ROOT, data, overrides={binding["path"]:companion}, check_paths=False)

    @active_source_contract
    def test_history_and_protected_metadata_tamper_fail(self):
        data = manifest()
        path = data["history_paths"][0]
        with self.assertRaisesRegex(sweep.SweepError, "differs from pinned baseline"):
            sweep.preservation(ROOT, data, overrides={path:(ROOT/path).read_bytes()+b"changed history\n"}, check_paths=False)
        path = "vault/capsules/tropo-charter.capsule.md"
        original = (ROOT/path).read_text()
        for field in ("version", "locked_by", "locked_at"):
            changed = re.sub(r"^"+field+r":.*$", field+": tampered", original, count=1, flags=re.M)
            self.assertNotEqual(changed, original)
            with self.assertRaisesRegex(sweep.SweepError, "differs from pinned baseline"):
                sweep.preservation(ROOT, data, overrides={path:changed.encode()}, check_paths=False)

    def test_duplicate_yaml_keys_rejected(self):
        for content in ("uid: abcdefab\nuid: abcdefcd", "enforced_enums:\n  state: [active]\n  state: [archived]"):
            with self.assertRaisesRegex(sweep.SweepError, "duplicate YAML key"):
                sweep.frontmatter("---\n" + content + "\n---\n")

    def test_missing_source_baseline_is_explicit_not_a_pass(self):
        data = manifest()
        data["baseline_commit"] = "0"*40
        with mock.patch.object(sweep,"git",side_effect=sweep.SweepError("fixture: unavailable history")):
            with self.assertRaisesRegex(sweep.SweepError, "cannot read pinned source baseline"):
                sweep.baseline_bytes(ROOT,data,data["guidance_paths"][0])

    @active_source_contract
    def test_undeclared_diff_path_fails(self):
        real_git = sweep.git
        def planted(root, *args):
            if args[:2] == ("diff", "--name-only"):
                return real_git(root, *args) + b"vault/tools/undeclared-reader.py\n"
            return real_git(root, *args)
        with mock.patch.object(sweep, "git", side_effect=planted):
            with self.assertRaisesRegex(sweep.SweepError, "undeclared-reader.py"):
                sweep.preservation(ROOT, manifest())

    @active_source_contract
    def test_operator_scratch_and_evidence_do_not_expand_the_runtime_allowlist(self):
        data = manifest()
        real_git = sweep.git
        def records(root, *args):
            if args[:2] == ("diff", "--name-only"):
                return real_git(root,*args) + (b"agents/fixture/.tropo-capsule/workspace/run/helper.py\n"
                    b"vault/pipeline-runs/fixture/artifacts/evidence.json\n")
            return real_git(root,*args)
        with mock.patch.object(sweep,"git",side_effect=records):
            sweep.preservation(ROOT,data)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path="vault/files/example.md"
            (root/path).parent.mkdir(parents=True)
            (root/path).write_text("---\ntype: dev-spec\n---\nEvidence.\n")
            self.assertFalse(sweep.implementation_source(root,data,path))
            (root/path).write_text("---\ntype: pipeline\n---\nRuntime definition.\n")
            self.assertTrue(sweep.implementation_source(root,data,path))
            self.assertTrue(sweep.implementation_source(root,data,"vault/files/new-reader.py"))
            self.assertTrue(sweep.implementation_source(root,data,"new-source.md"))

    @active_source_contract
    def test_provenance_is_idempotent_and_existing_attribution_survives(self):
        data = manifest()
        for path in data["changed_prose_paths"]:
            if not sweep.CAPSULE.fullmatch(path):
                continue
            current = (ROOT/path).read_text()
            self.assertEqual(sweep.add_provenance(current, data), current, path)
            baseline_fm,_ = sweep.frontmatter(sweep.baseline_bytes(ROOT,data,path).decode())
            current_fm,_ = sweep.frontmatter(current)
            for key,value in baseline_fm.items():
                if key not in {"modified","modified_by"}:
                    self.assertEqual(current_fm[key], value, f"{path}: {key}")
            provenance = str(current_fm.get(data["provenance"]["followup_key"], current_fm[sweep.PROVENANCE_KEY]))
            for field in ("modified","modified_by"):
                if field in baseline_fm:
                    self.assertIn(str(baseline_fm[field]), provenance)

    @active_source_contract
    def test_second_apply_proposes_no_edits(self):
        changes, _ = sweep.plan(ROOT, manifest())
        self.assertEqual(changes, [])


class CodeSeams(unittest.TestCase):
    def assert_schema_admission(self, schema):
        pattern = schema["$defs"]["uid"]["pattern"]
        values = ["a"*n for n in range(max(UID_SHAPES)+3)]
        for length in UID_SHAPES:
            good = "a"*length
            values.extend([good.upper(), "g"+good[1:], "x"+good, good+"x",
                           " "+good, good+" ", good+"\n", good+"\r\n", "\n"+good])
        values.append("per core validation check 1")
        for value in values:
            self.assertEqual(bool(re.search(pattern, value)), is_governed_uid_shape(value), repr(value))

    def test_typed_schema_admission_parity(self):
        self.assert_schema_admission(json.loads((ROOT/sweep.SCHEMA).read_text()))

    @active_source_contract
    def test_no_other_schema_values_changed_in_the_active_sweep(self):
        data = manifest()
        current = json.loads((ROOT/sweep.SCHEMA).read_text())
        baseline = json.loads(sweep.baseline_bytes(ROOT, data, sweep.SCHEMA))
        for key in ("pattern", "description"):
            current["$defs"]["uid"][key] = baseline["$defs"]["uid"][key]
        self.assertEqual(current, baseline)

    def test_scratch_eight_only_schema_is_detected(self):
        schema = json.loads((ROOT/sweep.SCHEMA).read_text())
        schema["$defs"]["uid"]["pattern"] = r"^[0-9a-f]{8}$"
        with self.assertRaises(AssertionError):
            self.assert_schema_admission(schema)

    def assert_plan_admission(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = root/"vault/files"
            files.mkdir(parents=True)
            for length in sorted(UID_SHAPES):
                uid = "a"*length
                (files/f"{uid}.md").write_text(f'---\nuid: "{uid}"\ntype: release-plan\n---\n')
                try:
                    fm = release_gate_inputs.plan_frontmatter(root, uid)
                except release_gate_inputs.GateInputError as exc:
                    self.fail(str(exc))
                self.assertEqual(fm["uid"], uid)
            for bad in ("BADBADAB", "../bad", "a"*(max(UID_SHAPES)+1), "per core check 1"):
                with self.assertRaises(release_gate_inputs.GateInputError):
                    release_gate_inputs.plan_frontmatter(root, bad)

    def test_existing_release_plan_and_journal_admission(self):
        self.assert_plan_admission()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for length in UID_SHAPES:
                uid = "b"*length
                self.assertEqual(publish_journal.journal_path(root,uid).name, uid+".jsonl")
            for bad in ("BADBADAB", "../../bad", "per core check 1", "c"*(max(UID_SHAPES)+1)):
                with self.assertRaises(publish_journal.PublishJournalValidationError):
                    publish_journal.journal_path(root,bad)

    def test_scratch_eight_only_plan_predicate_is_detected(self):
        with mock.patch.object(release_gate_inputs, "_is_governed_uid_shape",
                               side_effect=lambda uid: bool(re.fullmatch(r"[0-9a-f]{8}",uid))):
            with self.assertRaises(AssertionError):
                self.assert_plan_admission()

    def test_namespace_manifest_hash_behavior_is_unchanged(self):
        ns = tropo_update_namespace
        for length in UID_SHAPES:
            uid = "a"*length
            for path in (f"vault/files/{uid}.md", f"vault/files/name-{uid}.md"):
                self.assertEqual(ns.classify(path), ns.PRESERVE)
                self.assertEqual(ns.classify(path,{path:"a"*64},"a"*64),ns.REPLACE)
                self.assertEqual(ns.classify(path,{path:"a"*64},"b"*64),ns.USER_MODIFIED_SHIPPED)
            self.assertEqual(ns.classify(f"vault/tools/tropo-{uid}.py"),ns.REPLACE)
            self.assertEqual(ns.classify(f".tropo/schema/{uid}.md"),ns.REPLACE)

    @active_source_contract
    def test_completed_inputs_are_unchanged_in_the_active_sweep(self):
        data = manifest()
        for path in data["preserved_code_inputs"] + [r["path"] for r in data["code_exemptions"]]:
            self.assertEqual((ROOT/path).read_bytes(), sweep.baseline_bytes(ROOT,data,path),path)

    def test_named_local_exemptions_and_removed_dead_constants(self):
        data = manifest()
        for row in data["code_exemptions"]:
            self.assertEqual(row["classification"],"non_governed_identity")
            self.assertTrue(row["reason"] and row["evidence"])
            tree = ast.parse((ROOT/row["path"]).read_text())
            node = next(n for n in tree.body if isinstance(n,ast.Assign) and any(
                isinstance(t,ast.Name) and t.id=="_UID_RE" for t in n.targets))
            pattern = re.compile(ast.literal_eval(node.value.args[0]))
            self.assertIsNotNone(pattern.fullmatch("abcde123"))
            self.assertIsNone(pattern.fullmatch("abcde123abcd"))
        for path,names in {
            "vault/tools/tropo-publish-release.py":{"UID_RE"},
            "vault/tools/lib/event_identity.py":{"HEX8_RE"},
            "vault/tools/lib/tropo_update_namespace.py":{"_UID_RE","_SLUG_UID_RE"},
        }.items():
            self.assertFalse(assignment_names(ROOT/path) & names,path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
