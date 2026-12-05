"""Read-only owner guidance for an active helper whose framework file is gone."""
import importlib.util
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location('helper_registry_validator', TOOLS / 'tropo-validate.py')
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class HelperRegistry(unittest.TestCase):
    def test_already_upgraded_missing_helper_names_owner_action_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / '.tropo-studio/registries/agent-registry.yaml'
            registry.parent.mkdir(parents=True)
            original = ('agents:\n  5993a668:\n    type: session-agent\n'
                        '    name: sa.channel-health-monitor\n    status: active\n'
                        '    path: agents/sa/sa.channel-health-monitor/sa.channel-health-monitor.md\n')
            registry.write_text(original)
            (root / 'vault').mkdir()
            (root / '.tropo').mkdir()
            findings = validator.check_session_agent_paths(root)
            self.assertEqual(len(findings), 1)
            for text in ('[WARN]', 'agents.5993a668', 'agent-registry.yaml',
                         'agents/sa/sa.channel-health-monitor/sa.channel-health-monitor.md',
                         'owner', 'retired'):
                self.assertIn(text, findings[0])
            self.assertEqual(registry.read_text(), original)
            self.assertEqual(sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()),
                             ['.tropo-studio/registries/agent-registry.yaml'])
            run = subprocess.run(
                [sys.executable, str(TOOLS / 'tropo-validate.py'), '--customer', '--vault-path', str(root)],
                capture_output=True, text=True, timeout=60)
            self.assertIn(findings[0], run.stdout)
            self.assertEqual(registry.read_text(), original)
            target = root / 'agents/sa/sa.channel-health-monitor/sa.channel-health-monitor.md'
            target.parent.mkdir(parents=True)
            target.write_text('helper activation')
            self.assertEqual(validator.check_session_agent_paths(root), [])
            target.unlink()
            registry.write_text(original.replace('status: active', 'status: retired'))
            self.assertEqual(validator.check_session_agent_paths(root), [])

    def test_fresh_registry_does_not_advertise_retired_helper(self):
        source = TOOLS.parents[1] / 'vault/templates/.tropo-studio-skeleton/registries/agent-registry.yaml'
        self.assertNotIn('5993a668:', source.read_text())


if __name__ == '__main__':
    unittest.main()
