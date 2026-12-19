#!/usr/bin/env python3
"""R1 production capsule, native mint and bounded roadmap reader contracts."""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

from test_identity_layer_v194 import ROOT, TOOLS, _FlagFixture, _load, mint, template_leg

validator = _load("roadmap_contract_validator", TOOLS / "tropo-validate.py")
check_one = _load("roadmap_contract_check_one", TOOLS / "tropo-check-one.py")


class RoadmapFixture(_FlagFixture):
    def __init__(self):
        super().__init__()
        for relative in (
            "vault/capsules/tropo-roadmap.capsule.md",
            "vault/capsules/templates/roadmap.template.md",
            "vault/capsules/tropo-capsule-definition.capsule.md",
            # Bound by the capsule above since f015219a69e7: a Studio that holds the capsule holds its template.
            "vault/capsules/templates/capsule-definition.template.md",
        ):
            shutil.copy2(ROOT / relative, self.root / relative)
        self.refresh_registry()

    def refresh_registry(self):
        (self.root / template_leg.MINT_REGISTRY_REL).write_bytes(
            template_leg.build_mint_registry_bytes(self.root))


class RoadmapNativeMint(unittest.TestCase):
    def setUp(self):
        self.fixture = RoadmapFixture()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.env = dict(os.environ)
        self.env.pop("TROPO_ACTIVATION_UID", None)
        self.env["TROPO_MINT_STUDIO_ROOT"] = str(self.root)

    def snapshot(self):
        paths = list((self.root / "vault/files").glob("*.md"))
        paths.extend((self.root / "vault").glob("00-*"))
        paths.append(self.root / ".tropo-studio/dirty-counter.json")
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in paths if p.is_file()}

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "vault/tools/tropo-mint-id.py", *args],
            cwd=self.root, env=self.env, text=True, capture_output=True)

    def test_blank_title_refuses_before_uid_and_any_durable_write(self):
        before = self.snapshot()
        scratch = self.root / "agents/fixture/.tropo-capsule/workspace/roadmap"
        for title in (None, "", " ", "\t\n", "\u00a0", 7):
            for output_dir in (None, scratch):
                with self.subTest(title=title, scratch=bool(output_dir)):
                    with mock.patch.object(mint, "mint") as identity_mint:
                        with self.assertRaisesRegex(ValueError, "roadmap requires a non-empty --title"):
                            mint.mint_file("roadmap", author="stranger", title=title,
                                           studio_root=self.root, output_dir=output_dir)
                        identity_mint.assert_not_called()
                    self.assertEqual(self.snapshot(), before)
                    self.assertFalse(scratch.exists())

    def test_native_cli_title_guard_and_help(self):
        before = self.snapshot()
        for args in ((), ("--title", ""), ("--title", " \t ")):
            with self.subTest(args=args):
                result = self.cli("--type", "roadmap", "--author", "stranger", *args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("roadmap requires a non-empty --title", result.stderr)
                self.assertEqual(self.snapshot(), before)
        help_result = self.cli("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("required and non-blank for design-brief and roadmap",
                      " ".join(help_result.stdout.split()))

    def test_named_native_birth_is_active_and_has_its_exact_index_row(self):
        import json
        title = "A useful Studio roadmap"
        result = self.cli("--type", "roadmap", "--author", "stranger", "--title", title)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        uid = result.stdout.strip()
        rows = [json.loads(line) for line in
                (self.root / "vault/00-index.jsonl").read_text().splitlines() if line.strip()]
        row = next(row for row in rows if row.get("uid") == uid)
        path = self.root / row["path"]
        fm = template_leg._frontmatter_mapping(path.read_text(), path)
        for field, expected in (("uid", uid), ("type", "roadmap"), ("title", title),
                                ("status", "active"), ("state", "active")):
            self.assertEqual(fm[field], expected)
            self.assertEqual(row[field], expected)
        self.assertEqual(fm["releases"], [])
        self.assertEqual(fm["rows"], [])
        self.assertIn("## The road", path.read_text())
        self.assertFalse(template_leg.find_stray_mint_tokens(path.read_text(), "roadmap"))


class RoadmapReaders(unittest.TestCase):
    UID = "beef00000010"

    def setUp(self):
        self.fixture = RoadmapFixture()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.leg = template_leg.load_mint_template(self.root, "roadmap")
        self.path = self.root / "vault/files" / f"{self.UID}.md"
        self.text = template_leg.stamp(
            self.leg, uid=self.UID, date="2026-09-10", author="stranger",
            activation_uid=None, title="The Studio roadmap")
        self.text = template_leg.REQUIRED_PLACEHOLDER_RE.sub(
            "The next releases make the Studio useful.", self.text)
        self.path.write_text(self.text)

    def amend(self, **changes):
        fm = template_leg._frontmatter_mapping(self.text, self.path)
        fm.update(changes)
        body = self.text.split("\n---", 1)[1]
        self.path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---" + body)

    def enum_findings(self):
        return validator.check_enforced_enum_compliance(self.root, baseline={"signatures": {}})

    def test_status_drift_warns_without_ratcheting_and_task_control_errors(self):
        self.amend(status="speculating")
        task = self.root / "vault/files/beef00000011.md"
        task.write_text("---\nuid: beef00000011\ntype: task\nstatus: speculating\nstate: active\n---\n")
        findings, checked, errors, warnings = self.enum_findings()
        self.assertEqual((checked, errors, warnings), (2, 1, 1), findings)
        self.assertTrue(any("roadmap.status" in f and "[WARN]" in f
                            and "no ratchet" in f for f in findings), findings)
        self.assertTrue(any("task.status" in f and "[ERROR]" in f for f in findings), findings)
        # Real alternate reader: the fixed-default companion declares no inline
        # enum hints and roadmap has no dispatcher/pairing. It must not invent
        # a second, stricter status verdict from capsule prose.
        self.assertEqual(self.leg.enum_hints(), {})
        self.assertNotIn("roadmap", check_one.DISPATCHER)
        self.assertEqual(check_one.run_generic_mint_checks(self.UID, "roadmap", self.root), [])
        defects, summary = check_one.run_checks(self.UID, "roadmap", self.root, quiet=True)
        self.assertEqual(defects, 0, summary)
        self.assertNotIn("SKIP", summary)

    def test_status_advice_requires_both_explicit_capsule_declarations(self):
        self.amend(status="speculating")
        capsule = self.root / "vault/capsules/tropo-roadmap.capsule.md"
        original = capsule.read_text()
        for old, new in (("planning_value_drift: WARN", "planning_value_drift: ERROR"),
                         ("ratchet: false", "ratchet: true"),
                         ("roadmap_validation:", "unrelated_validation:")):
            with self.subTest(change=new):
                self.assertIn(old, original)
                capsule.write_text(original.replace(old, new))
                findings, checked, errors, warnings = self.enum_findings()
                self.assertEqual((checked, errors, warnings), (1, 1, 0), findings)
        capsule.write_text(original)
        findings, checked, errors, warnings = self.enum_findings()
        self.assertEqual((checked, errors, warnings), (1, 0, 1), findings)

    def test_state_and_malformed_status_keep_structural_error_grades(self):
        for changes, field in (({"state": "speculating"}, "state"),
                               ({"status": ["speculating"]}, "status")):
            with self.subTest(field=field):
                self.amend(**changes)
                findings, checked, errors, warnings = self.enum_findings()
                self.assertEqual((checked, errors, warnings), (1, 1, 0), findings)
                self.assertTrue(any(f"roadmap.{field}" in f and "[ERROR]" in f
                                    for f in findings), findings)

    def test_standing_roadmap_is_exempt_from_the_45_day_backlog_check(self):
        stale = (dt.date.today() - dt.timedelta(days=46)).isoformat()
        self.assertGreaterEqual(stale, validator.CHECK_UDB_GRANDFATHER_DATE)
        self.amend(modified=stale)
        _, baseline_checked, baseline_stale = validator.check_undispositioned_backlog(self.root)
        task = self.root / "vault/files/beef00000011.md"
        task.write_text("---\nuid: beef00000011\ntype: task\nstatus: active\nstate: active\n"
                        f"modified: '{stale}'\nowner: stranger\ntitle: Stale work control\n---\n")
        findings, checked, stale_count = validator.check_undispositioned_backlog(self.root)
        self.assertEqual((checked, stale_count), (baseline_checked + 1, baseline_stale + 1), findings)
        self.assertFalse(any(self.UID in f for f in findings), findings)
        self.assertTrue(any("beef00000011" in f for f in findings), findings)
        capsule = self.root / "vault/capsules/tropo-roadmap.capsule.md"
        fm = template_leg._frontmatter_mapping(capsule.read_text(), capsule)
        self.assertEqual(fm["meta_status_rollup"], {"standing": ["active"]})

    def test_actual_required_heading_and_same_day_version_floor(self):
        self.assertEqual(self.leg.required_sections(), ["The road"])
        self.assertEqual(set(self.leg.optional_sections()),
                         {"Slots", "Not on the road, and why", "Grooming log"})
        self.assertFalse(self.leg.grandfathers("2026-09-10", "1.0"))
        self.assertTrue(self.leg.grandfathers("2026-09-10", "0.9"))
        minimal = self.text.split("\n## Slots", 1)[0]
        self.path.write_text(minimal)
        self.assertEqual(check_one.run_generic_mint_checks(self.UID, "roadmap", self.root), [])
        self.path.write_text(minimal.replace("## The road", "## Another heading"))
        findings = check_one.run_generic_mint_checks(self.UID, "roadmap", self.root)
        self.assertTrue(any("MISSING-SECTION" in f and "The road" in f for f in findings), findings)
        self.path.write_text(self.path.read_text().replace("capsule_version: '1.0'", "capsule_version: '0.9'"))
        findings = check_one.run_generic_mint_checks(self.UID, "roadmap", self.root)
        self.assertFalse(any("MISSING-SECTION" in f for f in findings), findings)

    def test_quoted_code_is_not_an_unfilled_slot_and_prose_blames_the_file(self):
        """f0153f767778 (Po's Findings 8b and 14, Darin's 14): a mint token or
        REQUIRED placeholder quoted in a fenced code sample drew MALFORMED-MINT
        and INCOMPLETE, and the message then said "(tool defect, not an
        authoring gap)", sending the reader after a minter bug that did not
        exist. Through check-one's own generic tier: fenced is clean; the same
        bytes in prose still red both findings, and the stray-token message
        names the file and the unfilled slot, never the tool."""
        sample = "<<MINT:title>>\n<!-- REQUIRED: x -->\n"
        self.path.write_text(self.text + "\n```\n" + sample + "```\n")
        self.assertEqual(check_one.run_generic_mint_checks(self.UID, "roadmap", self.root), [])
        self.path.write_text(self.text + "\n~~~markdown\n" + sample + "~~~\n")
        self.assertEqual(check_one.run_generic_mint_checks(self.UID, "roadmap", self.root), [])

        self.path.write_text(self.text + "\n" + sample)
        findings = check_one.run_generic_mint_checks(self.UID, "roadmap", self.root)
        incomplete = [f for f in findings if "INCOMPLETE" in f]
        malformed = [f for f in findings if "MALFORMED-MINT" in f]
        self.assertEqual(len(incomplete), 1, findings)
        self.assertIn('"x"', incomplete[0])
        self.assertEqual(len(malformed), 1, findings)
        self.assertIn("[ERROR]", malformed[0])
        self.assertIn("<<MINT:title>>", malformed[0])
        self.assertNotIn("tool defect", malformed[0])
        self.assertIn(f"an unfilled slot in vault/files/{self.UID}.md", malformed[0])

    def test_yaml_uid_mint_token_and_binding_floors_still_fail(self):
        for replacement, marker in (
            (self.text.replace("rows: []", "rows: [unterminated"), "STAMPED-YAML"),
            (self.text.replace(self.UID, "malformed", 1), "ERROR"),
            (self.text + "\n<<MINT:uid>>\n", "MALFORMED-MINT"),
        ):
            with self.subTest(marker=marker):
                self.path.write_text(replacement)
                findings = check_one.run_generic_mint_checks(self.UID, "roadmap", self.root)
                self.assertTrue(any(marker in f and "[ERROR]" in f for f in findings), findings)
        self.path.write_text(self.text)
        template = self.root / "vault/capsules/templates/roadmap.template.md"
        template.write_text(template.read_text() + "\nChanged bound bytes.\n")
        findings = check_one.run_generic_mint_checks(self.UID, "roadmap", self.root)
        self.assertTrue(any("TEMPLATE-BINDING" in f and "[ERROR]" in f for f in findings), findings)
        with mock.patch.object(mint, "mint") as identity_mint:
            with self.assertRaises(template_leg.TemplateLegError):
                mint.mint_file("roadmap", author="stranger", title="Valid name", studio_root=self.root)
            identity_mint.assert_not_called()


class ReleasePlanMint(unittest.TestCase):
    UID = "beef00000020"
    REQUIRED = ["Thesis", "Foundation", "Streams", "Sub-Systems",
                "Blocking Decisions", "Ship Gates", "Out of Scope"]
    FAN_IN = {"dev_spec_uids", "fan_in_manifest_ref", "fan_in_digest",
              "release_activation_uid", "release_pipeline_run_uid"}

    def setUp(self):
        self.fixture = RoadmapFixture()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        for relative in ("vault/capsules/tropo-release-plan.capsule.md",
                         "vault/capsules/templates/release-plan.template.md"):
            shutil.copy2(ROOT / relative, self.root / relative)
        self.fixture.refresh_registry()
        self.leg = template_leg.load_mint_template(self.root, "release-plan")
        # The capsule's CURRENT version, read from the copy this fixture just made, never a literal. These cases pinned
        # "1.9" as the version a plan is minted at, which went red the day the capsule moved to 1.10 (T132, f01521c101a4);
        # what they mean is "a plan is minted at the capsule's version, and a plan at that version must carry the seven
        # sections". The literal 1.9 stays only where it is the threshold at which the seven sections began.
        capsule = (self.root / "vault/capsules/tropo-release-plan.capsule.md").read_text()
        found = re.search(r"^version: '([^']+)'", capsule, re.M)
        self.assertIsNotNone(found, "the fixture's release-plan capsule carries no version")
        self.current = found.group(1)

    def test_actual_native_mint_begins_at_design_without_lock_authored_fields(self):
        import json
        env = dict(os.environ)
        env.pop("TROPO_ACTIVATION_UID", None)
        env["TROPO_MINT_STUDIO_ROOT"] = str(self.root)
        result = subprocess.run(
            [sys.executable, "vault/tools/tropo-mint-id.py", "--type", "release-plan",
             "--author", "stranger", "--title", "Tropo-OS v9.9.9 — Release Plan"],
            cwd=self.root, env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        uid = result.stdout.strip()
        rows = [json.loads(line) for line in
                (self.root / "vault/00-index.jsonl").read_text().splitlines() if line.strip()]
        row = next(row for row in rows if row.get("uid") == uid)
        path = self.root / row["path"]
        fm = template_leg._frontmatter_mapping(path.read_text(), path)
        self.assertEqual(fm["status"], "design")
        self.assertEqual(row["status"], "design")
        self.assertEqual(fm["state"], "active")
        self.assertEqual(fm["capsule_version"], self.current)
        self.assertFalse(self.FAN_IN.intersection(fm))
        self.assertFalse({"streams", "gates", "ship_criteria", "sub_systems"}.intersection(fm))
        self.assertIn("REQUIRED:", fm["release_version"])
        self.assertEqual(self.leg.required_sections(), self.REQUIRED)
        for heading in self.REQUIRED:
            self.assertIn("## " + heading, path.read_text())

    def test_seven_sections_enforced_at_v19_and_v18_same_day_is_grandfathered(self):
        self.assertEqual(self.leg.required_sections(), self.REQUIRED)
        self.assertFalse(self.leg.grandfathers("2026-09-10", "1.9"))
        self.assertFalse(self.leg.grandfathers("2026-09-10", self.current),
                         "the capsule's current version must be one that enforces the seven sections")
        self.assertTrue(self.leg.grandfathers("2026-09-10", "1.8"))
        path = self.root / "vault/files" / f"{self.UID}.md"
        stamped = template_leg.stamp(self.leg, uid=self.UID, date="2026-09-10",
                                    author="stranger", activation_uid=None,
                                    title="Tropo-OS v9.9.9 — Release Plan")
        authored = template_leg.REQUIRED_PLACEHOLDER_RE.sub("Authored content.", stamped)
        authored = authored.replace('release_version: "Authored content."', 'release_version: "9.9.9"')
        path.write_text(authored)
        self.assertEqual(check_one.run_generic_mint_checks(self.UID, "release-plan", self.root), [])
        for heading in self.REQUIRED:
            with self.subTest(heading=heading):
                missing = authored.replace("## " + heading + "\n", "## Changed heading\n")
                path.write_text(missing)
                findings = check_one.run_generic_mint_checks(self.UID, "release-plan", self.root)
                self.assertTrue(any("MISSING-SECTION" in f and f"'{heading}'" in f
                                    for f in findings), findings)
                self.assertIn(f"capsule_version: '{self.current}'", missing, "the plan was not stamped at the capsule's version")
                path.write_text(missing.replace(f"capsule_version: '{self.current}'", "capsule_version: '1.8'"))
                findings = check_one.run_generic_mint_checks(self.UID, "release-plan", self.root)
                self.assertFalse(any("MISSING-SECTION" in f for f in findings), findings)


    def test_old_v25_plan_is_grandfathered_without_weakening_other_types(self):
        path = self.root / "vault/files" / f"{self.UID}.md"
        stamped = template_leg.stamp(self.leg, uid=self.UID, date="2026-05-20",
                                    author="stranger", activation_uid=None,
                                    title="An older release plan")
        authored = template_leg.REQUIRED_PLACEHOLDER_RE.sub("Authored content.", stamped)
        self.assertIn(f"capsule_version: '{self.current}'", authored, "the plan was not stamped at the capsule's version")
        authored = authored.replace(f"capsule_version: '{self.current}'", "capsule_version: '2.5'")
        authored = authored.replace("## Ship Gates", "## Historical verification")
        path.write_text(authored)
        self.assertTrue(self.leg.grandfathers("2026-05-20", "2.5"))
        self.assertEqual(check_one.run_generic_mint_checks(self.UID, "release-plan", self.root), [])
        path.write_text(authored.replace("2026-05-20", "2026-09-10")
                       .replace("capsule_version: '2.5'", f"capsule_version: '{self.current}'"))
        findings = check_one.run_generic_mint_checks(self.UID, "release-plan", self.root)
        self.assertTrue(any("MISSING-SECTION" in f and "Ship Gates" in f for f in findings), findings)

        # Other types retain the existing version-first contract even when an
        # instance claims an earlier authoring date than its matching template.
        roadmap_leg = template_leg.load_mint_template(self.root, "roadmap")
        self.assertFalse(roadmap_leg.grandfathers("2026-05-20", "1.0"))
        roadmap = template_leg.stamp(roadmap_leg, uid=self.UID, date="2026-05-20",
                                    author="stranger", activation_uid=None,
                                    title="A roadmap control")
        roadmap = template_leg.REQUIRED_PLACEHOLDER_RE.sub("Authored content.", roadmap)
        path.write_text(roadmap.replace("## The road", "## Another heading"))
        findings = check_one.run_generic_mint_checks(self.UID, "roadmap", self.root)
        self.assertTrue(any("MISSING-SECTION" in f and "The road" in f for f in findings), findings)


class PlanningLabelDeclarations(unittest.TestCase):
    def test_labels_are_optional_and_existing_companion_bytes_are_unchanged(self):
        import hashlib
        # task moved to 4.10 at spec B f0153c38450b (the close fields); the
        # label this test is about is unchanged.
        for type_name, version in (("task", "4.10"), ("design-brief", "3.7"),
                                   ("design-spec", "2.2")):
            with self.subTest(type_name=type_name):
                capsule = ROOT / "vault/capsules" / f"tropo-{type_name}.capsule.md"
                text = capsule.read_text()
                fm = template_leg._frontmatter_mapping(text, capsule)
                self.assertEqual(str(fm["version"]), version)
                optional = text.split("Optional Frontmatter", 1)[1].split("\n## ", 1)[0]
                self.assertIn("| `target_release` | string | Optional release planning label;", optional)
        # Pre-R1 companion bytes, read from the unchanged primary clone on
        # 2026-09-10. Label declaration changes do not rewrite native births.
        for type_name, expected in {
            "task": "cf7dd1ad42866e48beadb25198d0751451a73a9c853fdb09f2de79c4e389a998",
            "design-brief": "532a9082275a94cd9ef76cb00fb35b8b20f1cd58237aab1ac2d334fba45a023d",
        }.items():
            with self.subTest(companion=type_name):
                template = ROOT / "vault/capsules/templates" / f"{type_name}.template.md"
                self.assertEqual(hashlib.sha256(template.read_bytes()).hexdigest(), expected)
        capsule = ROOT / "vault/capsules/tropo-release-plan.capsule.md"
        fm = template_leg._frontmatter_mapping(capsule.read_text(), capsule)
        self.assertEqual(fm["enforced_enums"]["status"]["canonical"],
                         ["design", "specify", "locked", "active", "build", "done", "cancelled"])
        self.assertEqual((ROOT / template_leg.MINT_REGISTRY_REL).read_bytes(),
                         template_leg.build_mint_registry_bytes(ROOT))


if __name__ == "__main__":
    unittest.main()
