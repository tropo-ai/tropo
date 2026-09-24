#!/usr/bin/env python3
"""Build-copy sanitation preserves mint binding integrity (f0153835bb6d)."""
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))


class ReleaseScopeSanitation(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("scope_sanitation_builder", TOOLS / "tropo-build-release.py")
        self.builder = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.builder
        spec.loader.exec_module(self.builder)
        self.builder.DRY_RUN = False
        self.leg = self.builder._load_vault_lib("scope_sanitation_template_leg", "template_leg.py")
        self.box = Path(tempfile.mkdtemp(prefix="scope-sanitize-")).resolve()
        self.addCleanup(shutil.rmtree, self.box, True)
        (self.box / "vault/files").mkdir(parents=True)
        (self.box / "vault/capsules/templates").mkdir(parents=True)
        self.sources = {}
        for name in ("list", "task"):
            for rel in (f"vault/capsules/tropo-{name}.capsule.md", f"vault/capsules/templates/{name}.template.md"):
                self.sources[rel] = (ROOT / rel).read_bytes()
                (self.box / rel).write_bytes(self.sources[rel])
        registry = ROOT / "vault/capsules/mint-registry.json"
        self.source_registry = registry.read_bytes() if registry.exists() else None
        self.registry = self.box / "vault/capsules/mint-registry.json"
        self.registry.write_bytes(self.leg.build_mint_registry_bytes(self.box))
        self.template = self.box / "vault/capsules/templates/list.template.md"
        self.capsule = self.box / "vault/capsules/tropo-list.capsule.md"
        self.addCleanup(self.assert_sources_unchanged)

    def assert_sources_unchanged(self):
        for rel, data in self.sources.items():
            self.assertEqual((ROOT / rel).read_bytes(), data, rel)
        registry = ROOT / "vault/capsules/mint-registry.json"
        self.assertEqual(registry.read_bytes() if registry.exists() else None, self.source_registry)

    def sanitize(self):
        self.builder.step_10_sanitize_argo_identity(str(self.box))

    def test_real_inline_comment_is_removed_and_typed_binding_resolves(self):
        before = self.template.read_bytes()
        line = b"extraction_scope: argo-reference   # argo-private for a private list\n"
        self.assertIn(line, before, "the regression premise must use the actual source spelling")
        capsule_before = self.capsule.read_bytes()
        task_before = (self.box / "vault/capsules/tropo-task.capsule.md").read_bytes()
        old_hash = hashlib.sha256(before).hexdigest().encode()
        self.sanitize()
        after = self.template.read_bytes()
        self.assertEqual(after, before.replace(line, b""))
        new_hash = hashlib.sha256(after).hexdigest().encode()
        self.assertEqual(self.capsule.read_bytes(), capsule_before.replace(old_hash, new_hash))
        self.assertEqual((self.box / "vault/capsules/tropo-task.capsule.md").read_bytes(), task_before)
        bound = self.leg.load_mint_template(self.box, "list")
        self.assertEqual(bound.scaffold.encode(), after)
        self.assertEqual(bound.capsule_version, "1.0")
        self.assertEqual(re.findall(rb"<<MINT:[^>]+>>", after), re.findall(rb"<<MINT:[^>]+>>", before))
        snapshot = {p: p.read_bytes() for p in (self.template, self.capsule, self.registry)}
        self.sanitize()
        self.assertEqual({p: p.read_bytes() for p in snapshot}, snapshot, "second sanitation must be idempotent")

    def test_only_exact_top_level_scalar_is_removed_with_other_bytes_preserved(self):
        cases = ("argo-reference", "argo-reference  # comment", "'argo-reference'",
                 '"argo-reference" # comment', '"argo-reference"')
        planted = []
        for index, scalar in enumerate(cases):
            for final in (False, True):
                field = "extraction_scope: " + scalar
                remaining = 'title: "<<MINT:title>>"\nother: keep'
                head = remaining + "\n" + field if final else field + "\n" + remaining
                body = '\n---\n\nextraction_scope: argo-reference\nquoted: "argo-reference"\n'
                path = self.box / f"case-{index}-{final}.md"
                path.write_text("---\n" + head + body)
                # The existing final-line behavior leaves the preceding newline.
                expected = "---\n" + remaining + ("\n" if final else "") + body
                planted.append((path, expected))
        negatives = ("argo-private", "ship", "argo-reference-extra", "argo-reference#not-a-comment",
                     "'argo-reference # inside quotes'", '"argo-reference extra"')
        for index, scalar in enumerate(negatives):
            path = self.box / f"negative-{index}.md"
            text = ('---\nextraction_scope: ' + scalar + '\nnested:\n  extraction_scope: argo-reference\n'
                    'description: "extraction_scope: argo-reference"\n---\n<<MINT:uid>>\n')
            path.write_text(text)
            planted.append((path, text))
        for index, text in enumerate((
                '---\ndescription: "historical mention\nextraction_scope: argo-reference\ncontinued"\n---\nbody\n',
                '---\nextraction_scope: argo-reference\n  continued scalar value\n---\nbody\n')):
            path = self.box / f"multiline-{index}.md"
            path.write_text(text)
            planted.append((path, text))
        self.sanitize()
        for path, expected in planted:
            self.assertEqual(path.read_text(), expected, path.name)

    def test_crlf_bytes_survive_field_removal_and_companion_repin(self):
        # The existing binding loader requires an LF opening fence. All other
        # lines, including the closing fence, use CRLF and must stay that way.
        before_lf = self.template.read_bytes()
        before = b"---\n" + before_lf[4:].replace(b"\n", b"\r\n")
        self.template.write_bytes(before)
        old_lf_hash = hashlib.sha256(before_lf).hexdigest().encode()
        old_hash = hashlib.sha256(before).hexdigest().encode()
        capsule_lf = self.capsule.read_bytes()
        capsule_before = (b"---\n" + capsule_lf[4:].replace(b"\n", b"\r\n")).replace(old_lf_hash, old_hash)
        self.capsule.write_bytes(capsule_before)
        self.registry.write_bytes(self.leg.build_mint_registry_bytes(self.box))
        self.assertEqual(self.leg.load_mint_template(self.box, "list").scaffold.encode(), before)
        ordinary = self.box / "crlf.md"
        ordinary.write_bytes(b'---\r\ntitle: keep\r\nextraction_scope: "argo-reference" # final\r\n---\r\nbody\r\n')
        self.sanitize()
        expected = before.replace(b"extraction_scope: argo-reference   # argo-private for a private list\r\n", b"")
        self.assertEqual(self.template.read_bytes(), expected)
        new_hash = hashlib.sha256(expected).hexdigest().encode()
        self.assertEqual(self.capsule.read_bytes(), capsule_before.replace(old_hash, new_hash))
        self.assertEqual(ordinary.read_bytes(), b'---\r\ntitle: keep\r\n\r\n---\r\nbody\r\n')
        self.assertEqual(self.leg.load_mint_template(self.box, "list").scaffold.encode(), expected)

    def test_stale_original_companion_refuses_before_any_sanitizer_write(self):
        self.template.write_bytes(self.template.read_bytes() + b"\ncorrupt original companion\n")
        snapshot = {p: p.read_bytes() for p in (self.template, self.capsule, self.registry)}
        with self.assertRaisesRegex(ValueError, "companion hash drift"):
            self.sanitize()
        self.assertEqual({p: p.read_bytes() for p in snapshot}, snapshot)

    def test_post_regeneration_template_mutation_still_refuses_typed_binding(self):
        self.sanitize()
        self.leg.load_mint_template(self.box, "list")
        self.template.write_bytes(self.template.read_bytes() + b"\npost-regeneration corruption\n")
        with self.assertRaisesRegex(self.leg.TemplateLegError, "companion hash drift"):
            self.leg.load_mint_template(self.box, "list")


if __name__ == "__main__":
    unittest.main()
