"""f0153318824f: companion setup works on a Studio whose agent registry still has the older sections.

An upgrade leaves the registry as the owner has it, so `system_agents:` / `user_agents:` survive. Companion setup reads
them, adds its rows where that shape keeps commissioned agents, and converts nothing (Argus A228,
evt_b51c083be28ac6fe_00004126). The unit cases run the writer on invented registries; the last class runs the two
commands on a real package (built from HEAD).

    python3 -B -m pytest vault/tools/tests/test_legacy_registry_f0153318824f.py
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

import pytest
import yaml

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import governed_path as GP  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


genesis = _load("legacy_registry_genesis", TOOLS / "tropo-genesis-companions.py")
CAL, DARIN = genesis.COMPANIONS
PO = genesis.PO_SPEC
IDS = {"po": {"party_uid": "aaaa00000001"}, "cal": {"party_uid": "aaaa00000002"},
       "darin": {"party_uid": "aaaa00000003"}}

HEAD = """# Vault Agent Registry
version: 1

system_agents:
  6742f183:
    name: sa.first-use-walker   # shipped
    class: session-agent
    status: active

"""
EMPTY = HEAD + "user_agents: {}   # your commissioned agents go here\n"
POPULATED = HEAD + """user_agents:
    bbbb00000001:
        name: mo
        class: crew
        my_own_field: keep me   # the owner's
    # a note the owner left under the last row

# Settings below the agents.
settings:
  colour: green
"""
SYSTEM_ONLY = HEAD
CURRENT = """version: 1
agents:
  bbbb00000001:
    name: mo
    class: crew
"""


def studio(tmp_path, text):
    path = tmp_path / ".tropo-studio" / "registries" / "agent-registry.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def add(tmp_path, *specs):
    return genesis._append_registry_rows(tmp_path, IDS, specs=specs or (PO,))


def kept_lines(before, after):
    """Every old line is still there, in order."""
    rest = iter(after.splitlines())
    return [line for line in before.splitlines() if not any(line == other for other in rest)]


@pytest.mark.parametrize("text, section, changed", [
    (EMPTY, "user_agents", ["user_agents: {}   # your commissioned agents go here"]),
    (POPULATED, "user_agents", []), (SYSTEM_ONLY, "user_agents", []), (CURRENT, "agents", [])])
def test_rows_go_where_the_shape_keeps_them_and_nothing_else_changes(tmp_path, text, section, changed):
    path = studio(tmp_path, text)
    assert add(tmp_path, PO, CAL) is True
    after = path.read_text(encoding="utf-8")
    was, now = yaml.safe_load(text), yaml.safe_load(after)
    assert set(now[section]) == set(was.get(section) or {}) | {"aaaa00000001", "aaaa00000002"}
    assert now[section]["aaaa00000001"]["name"] == "po" and now[section]["aaaa00000002"]["name"] == "cal"
    for key, value in was.items():
        if key != section:
            assert now[key] == value, key
    for key, row in (was.get(section) or {}).items():
        assert now[section][key] == row
    assert kept_lines(text, after) == changed, after
    if section != "agents":
        assert "agents" not in now, "the file was converted"
    if text == EMPTY:
        assert "# your commissioned agents go here" in after


def test_the_current_shape_is_written_byte_for_byte_as_before(tmp_path):
    path = studio(tmp_path, CURRENT)
    add(tmp_path, PO)
    assert path.read_text(encoding="utf-8").startswith(CURRENT.rstrip() + "\n\n  'aaaa00000001':\n    class: crew\n")


@pytest.mark.parametrize("text", [EMPTY, POPULATED, SYSTEM_ONLY, CURRENT])
def test_a_second_run_changes_nothing(tmp_path, text):
    path = studio(tmp_path, text)
    add(tmp_path, PO, CAL, DARIN)
    once = path.read_bytes()
    assert add(tmp_path, PO, CAL, DARIN) is False and path.read_bytes() == once


@pytest.mark.parametrize("text", [HEAD + "user_agents:\n  cccc00000001:\n    name: po\n",
                                  CURRENT + "user_agents:\n  cccc00000001:\n    name: po\n"])
def test_a_companion_already_named_in_any_section_is_found_and_not_added_again(tmp_path, text):
    path = studio(tmp_path, text)
    before = path.read_bytes()
    assert genesis._registry_identity(tmp_path, "po", GP)[0] == "cccc00000001"
    assert add(tmp_path, PO) is False and path.read_bytes() == before


@pytest.mark.parametrize("text, words", [
    (HEAD + "user_agents: {}\nuser_agents: {}\n", "repeated key"),
    (HEAD + "user_agents:\n  dddd00000001:\n    name: a\n  dddd00000001:\n    name: b\n", "repeated key"),
    (HEAD + "user_agents:\n  6742f183:\n    name: mine\n", "6742f183"),
    (HEAD + "user_agents:\n  dddd00000001:\n    name: po\n  dddd00000002:\n    name: Po\n", "po"),
    (HEAD + "user_agents: {dddd00000001: {name: mo}}\n", "one line"),
    (HEAD + "user_agents:\n  - name: mo\n", "user_agents"),
    ("version: 1\nsettings: {}\n", "no agents mapping")])
def test_an_ambiguous_or_unwritable_registry_is_refused_before_anything_is_written(tmp_path, text, words):
    path = studio(tmp_path, text)
    with pytest.raises(genesis.CompanionGenesisError) as refused:
        genesis._registry_identity(tmp_path, "po", GP)
        add(tmp_path, PO)
    assert words in str(refused.value), str(refused.value)
    assert path.read_text(encoding="utf-8") == text


# Argus A228, evt_b51c083be28ac6fe_00004136: the party a row speaks as is its `party_uid`, else its key.
SHARED = HEAD + "  aaaa0000000f:\n    name: other\n    party_uid: %s\nuser_agents: {}\n"


@pytest.mark.parametrize("text", [
    HEAD + "user_agents:\n  bbbb0000000f:\n    name: x\n    party_uid: cccc0000000f\n  dddd0000000f:\n"
           "    name: y\n    party_uid: cccc0000000f\n",
    HEAD + "user_agents:\n  bbbb0000000f:\n    name: x\n    party_uid: cccc0000000f\n  cccc0000000f:\n"
           "    name: y\n"])
def test_one_party_id_on_two_existing_rows_is_refused(tmp_path, text):
    path = studio(tmp_path, text)
    with pytest.raises(genesis.CompanionGenesisError, match="cccc0000000f"):
        add(tmp_path, PO)
    assert path.read_text(encoding="utf-8") == text


def test_a_new_row_never_takes_a_party_id_another_row_speaks_as(tmp_path):
    path = studio(tmp_path, SHARED % IDS["po"]["party_uid"])
    with pytest.raises(genesis.CompanionGenesisError, match=IDS["po"]["party_uid"]):
        add(tmp_path, PO)
    assert path.read_text(encoding="utf-8") == SHARED % IDS["po"]["party_uid"]


def test_crew_resolution_reads_every_section(tmp_path):
    studio(tmp_path, HEAD + "user_agents:\n  cccc00000001:\n    name: po\n  cccc00000002:\n    name: cal\n")
    parties = genesis._registry_party_uids(tmp_path, GP)
    assert (parties["po"], parties["cal"]) == ("cccc00000001", "cccc00000002")


mint = _load("legacy_registry_mint", TOOLS / "tropo-mint-id.py")


@pytest.mark.parametrize("section", ["user_agents", "system_agents", "agents"])
def test_mint_finds_its_author_in_any_section(tmp_path, section):
    """Mint looks its author up on every call, so a registry it cannot read stops every new record."""
    studio(tmp_path, f"version: 1\n{section}:\n  eeee00000001:\n    name: mo\n    type: agent\n"
                     "    generation-prefix: M\n")
    assert mint._registered_agent_generation(tmp_path, "mo-m3") == ("mo", "M3")
    assert mint._registered_agent_generation(tmp_path, "somebody") is None


def test_one_author_listed_twice_mints_as_that_author(tmp_path):
    """Two rows for one agent, in different sections with different prefixes: the answer comes from the author's own
    name and number, never from which row is read first."""
    row = "  eeee0000000{}:\n    name: mo\n    type: agent\n    generation-prefix: {}\n"
    studio(tmp_path, "version: 1\nagents:\n" + row.format(1, "M") + "user_agents:\n" + row.format(2, "G"))
    assert mint._registered_agent_generation(tmp_path, "mo-m3") == ("mo", "M3")
    assert mint._registered_agent_generation(tmp_path, "mo-g3") == ("mo", "G3")
    assert mint._registered_agent_generation(tmp_path, "mo-x3") is None


def test_mint_still_refuses_a_registry_with_no_section_at_all(tmp_path):
    studio(tmp_path, "version: 1\nsettings: {}\n")
    with pytest.raises(RuntimeError, match="no agents mapping"):
        mint._registered_agent_generation(tmp_path, "somebody")


base = _load("legacy_registry_package", Path(__file__).with_name("test_companion_genesis_and_boot.py"))


class OnARealPackage(unittest.TestCase):
    """The two commands on a built box whose registry is the skeleton an older release shipped."""

    setUpClass = classmethod(base.BuiltW6Package.setUpClass.__func__)
    tearDownClass = classmethod(base.BuiltW6Package.tearDownClass.__func__)
    fixture_studio = base.BuiltW6Package.fixture_studio
    first_boot = base.BuiltW6Package.first_boot
    genesis_command = base.BuiltW6Package.genesis_command
    mint_founder = base.BuiltW6Package.mint_founder

    def run_setup(self, studio_dir, *args):
        done = subprocess.run(self.genesis_command(studio_dir, *args), cwd=str(studio_dir), capture_output=True,
                              text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-1200:])
        return json.loads(done.stdout)

    def test_both_commands_and_a_retry_on_an_old_registry(self):
        box = self.fixture_studio("legacy-registry", po_fixture=False)
        path = box / ".tropo-studio" / "registries" / "agent-registry.yaml"
        path.write_text(EMPTY, encoding="utf-8")
        self.first_boot(box)
        self.mint_founder(box)
        po = self.run_setup(box, "--po")["companions"]["po"]["party_uid"]
        sent = subprocess.run(
            [sys.executable, str(box / "vault/tools/tropo-emit-event.py"), "--as", "po", "--source", "/agents/po",
             "--type", "tropo.broadcast.crew", "--lifecycle", "ephemeral", "--data", '{"headline": "hi"}'],
            cwd=str(box), capture_output=True, text=True, timeout=120)
        self.assertEqual(sent.returncode, 0, sent.stderr[-800:])
        cal = self.run_setup(box, "--accept", "cal")["companions"]["cal"]["party_uid"]
        now = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertNotIn("agents", now)
        self.assertEqual({now["user_agents"][uid]["name"] for uid in (po, cal)}, {"po", "cal"})
        self.assertEqual(now["system_agents"], yaml.safe_load(EMPTY)["system_agents"])
        task = subprocess.run(
            [sys.executable, str(box / "vault/tools/tropo-mint-id.py"), "--type", "task", "--title",
             "An invented task", "--author", "po"], cwd=str(box), capture_output=True, text=True, timeout=120)
        self.assertEqual(task.returncode, 0, (task.stderr or task.stdout)[-800:])
        once = path.read_bytes()
        self.assertTrue(self.run_setup(box, "--po").get("po_already_present"))
        self.run_setup(box, "--accept", "cal")
        self.assertEqual(path.read_bytes(), once)
