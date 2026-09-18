#!/usr/bin/env python3
"""Locked promotion ACs: real command heads, scratch state, stubbed outward boundaries.

dev-spec f01509d2252a AC9 (Argus A183 rulings, 2026-09-17): the Promotion class
resolved a named activation, ran the ship shadow over its run folder, recorded
fire_authorized into that run's journal and attached the orchestrator's scorecard
producer; all of that left the publisher with the run. Its four assertions on
mechanisms that stay (the published-release guard's arms, the incomplete-saga
resume, the receipt warnings, the guard running before preflight) moved to
test_publish_reads_folder.py on release-folder fixtures. The static contracts stay.
"""
import ast
import importlib.util
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
_spec = importlib.util.spec_from_file_location('_named_publisher', TOOLS / 'tropo-publish-release.py')
pub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pub)
SAGA = pub._saga()
ORCHESTRATOR = pub._load_vault_lib_by_path(
    "tropo_publish_release_orchestrator", TOOLS / "tropo-release.py")
# The publisher no longer loads the pipeline engine (f01509d2252a AC9); the scorecard
# chain suite still needs its event reader, so it comes from the orchestrator.
RUNTIME = ORCHESTRATOR._load_vault_lib_by_path(
    "tropo_publish_pipeline_runtime", TOOLS / "9e7003b1.py") if hasattr(
        ORCHESTRATOR, "_load_vault_lib_by_path") else pub._load_vault_lib_by_path(
    "tropo_publish_pipeline_runtime", TOOLS / "9e7003b1.py")


def selection_violations(source):
    """In-module reachable-function tripwire, including nested verifier closures.

    This does not claim to analyze imported modules or subprocess programs.
    Directory iteration for receipts/assets is not record/run selection.
    """
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    todo = ['cmd_promote', 'cmd_fire', 'cmd_preflight', 'cmd_defer']
    seen, violations = set(), []
    while todo:
        name = todo.pop()
        if name in seen or name not in functions:
            continue
        seen.add(name)
        function = functions[name]
        nodes = list(ast.walk(function))
        # Carry aliases of the two selection roots through assignments.
        aliases = {'RELEASES_DIR'}
        for _ in range(len(nodes)):
            before = set(aliases)
            for node in nodes:
                if isinstance(node, ast.Assign):
                    value = ast.unparse(node.value)
                    if 'pipeline-runs' in value or any(isinstance(x, ast.Name) and x.id in aliases or isinstance(x, ast.Attribute) and x.attr == 'RELEASES_DIR' for x in ast.walk(node.value)):
                        aliases.update(x.id for target in node.targets for x in ast.walk(target) if isinstance(x, ast.Name))
            if aliases == before:
                break
        for node in nodes:
            if isinstance(node, ast.Attribute) and node.attr in {'st_mtime', 'getmtime', 'getctime'}:
                violations.append((name, node.attr))
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    todo.append(node.func.id)
                operation = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
                if operation in {'sorted', 'glob', 'iterdir', 'max'}:
                    expression = ast.unparse(node)
                    if 'pipeline-runs' in expression or any(isinstance(x, ast.Name) and x.id in aliases or isinstance(x, ast.Attribute) and x.attr == 'RELEASES_DIR' for x in ast.walk(node)):
                        violations.append((name, operation))
    return violations


def runbook_violations(source):
    tree = ast.parse(source)
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    # Walking Constant nodes includes the literal portions of JoinedStr f-strings.
    literals = [n.value for n in ast.walk(main) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    return [v for v in literals if 'echo "' in v or ('PUBLISH' in v and '5.' in v) or 'tropo-publish-release.py stage' in v or 'tropo-publish-release.py --fire' in v]


def assert_candidate(test, source):
    import yaml
    document = yaml.safe_load(source)
    steps = [step for job in document['jobs'].values() for step in job['steps']]
    upload = next(s for s in steps if str(s.get('uses', '')).startswith('actions/upload-artifact'))
    test.assertEqual(upload['with']['path'], '${{ runner.temp }}/candidate')
    test.assertEqual(upload['with']['name'], 'candidate-${{ github.sha }}')
    test.assertEqual(upload['if'], 'always()')
    test.assertEqual(upload['with']['retention-days'], 14)
    reports = [s for s in steps if '--phase candidate' in s.get('run', '')]
    test.assertEqual(len(reports), 1)
    test.assertTrue(reports[0]['continue-on-error'])
    # The gates read a scratch copy, never the sealed canonical box (Argus A180, f01550956a98).
    for literal in ['--extracted-tree', '${RUNNER_TEMP}/candidate-gates/box', 'GITHUB_STEP_SUMMARY', 'Spine A item 1']:
        test.assertIn(literal, reports[0]['run'])
    test.assertNotIn('${RUNNER_TEMP}/candidate/box', reports[0]['run'])
    test.assertNotIn('--version-string', reports[0]['run'])
    test.assertNotIn('NOT YET IN THIS LANE', source)
    test.assertRegex(source, r'2026-09-\d\d')


class StaticContract(unittest.TestCase):
    def test_reachable_selection_and_planted_negative(self):
        source = (TOOLS / 'tropo-publish-release.py').read_text()
        self.assertEqual(selection_violations(source), [])
        for statement in ['max(RELEASES_DIR.iterdir(), key=os.path.getctime)', 'sorted(RELEASES_DIR.glob("*"))', 'runs = Path("vault/pipeline-runs"); sorted(runs.glob("*"))']:
            planted = source.replace('def cmd_preflight(args) -> int:', 'def cmd_preflight(args) -> int:\n    ' + statement)
            self.assertTrue(selection_violations(planted), statement)

    def test_candidate_workflow_and_negative(self):
        source = (TOOLS.parents[1] / '.github/workflows/candidate.yml').read_text()
        assert_candidate(self, source)
        with self.assertRaises(AssertionError):
            assert_candidate(self, source.replace('path: ${{ runner.temp }}/candidate', 'path: ${{ runner.temp }}/candidate/CANDIDATE-BOX-MANIFEST.json'))

    def test_build_runbook_joined_strings_and_negative(self):
        source = (TOOLS / 'tropo-build-release.py').read_text()
        self.assertEqual(runbook_violations(source), [])
        for required in ['cold-boot-test.playbook.md', 'Stranger-walk', 'Generate RELEASE-NOTES.md']:
            self.assertIn(required, source)
        planted = source.replace('def main():', '''def main():
    print(f'  5. PUBLISH {new_version}')
    print(f'echo "v{new_version}"')''')
        self.assertTrue(runbook_violations(planted))


if __name__ == '__main__':
    unittest.main()
