#!/usr/bin/env python3
"""f0153fc140fd: the emit tool's address guard accepts only ids an inbox drain reads.

`_guard_subject_axis` (Argus A106, 2026-06-09) exists so a directed message can never be addressed to an id the recipient's drain does not
read. It built its allowed set from two sources: the PARTY uids of the unified entries in vault/agents/, and every KEY of
.tropo-studio/registries/agent-registry.yaml. The registry key is the agent's BADGE, which the registry itself calls "administrative only"
(`party_uid:` on the row names the messaging axis; Mike's badge and party uid coincide). For Orpheus, Metis, Argus and Talos the badge is
not the party uid, so the guard accepted four ids no drain reads: 25 directed messages (24 of them Vela's, September to 12 October 2026)
were accepted silently and listed by nobody's inbox. Vela V88 measured it on 28 November 2026.

The rule these tests pin: a registry row contributes the id its `party_uid:` names, or its key when it names none (a dormant agent has no other
id). Fixtures carry the rule; one test runs it on the real tree. The sender side (`_guard_party_axis`) and the validator's own reader
(`event_validators._registered_party_uids`, Check 22) share the definition, so they are checked for agreement.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EMIT = ROOT / "vault" / "tools" / "tropo-emit-event.py"
VALIDATORS = ROOT / ".tropo" / "scripts" / "lib" / "event_validators.py"
MESSAGE = "tropo.message.sent"

REGISTRY = """\
version: 1
agents:
  3af03085:
    class: crew
    party_uid: c387a949   # the badge key above is administrative only; messaging runs on party_uid
    name: Orpheus
  d79e1fa7:
    class: crew
    party_uid: 34cf0f1c
    name: Talos
  7b921d17:
    class: crew
    party_uid: 7b921d17   # Mike: the badge and the party uid coincide
    name: Mike
  0ed7540d:
    class: crew
    name: Jules           # no party_uid: the key is the only id this agent has
  aabbccddeeff:
    class: crew
    party_uid: 112233445566   # accepts-both: a 12-hex party uid
    name: Composite
  5e5e5e5e:
    class: crew
    party_uid: not-a-uid     # malformed: the row must not vanish, so its key stays
    name: Malformed
"""


def load(path: Path, name: str):
    # the emit tool is a script: `from lib import ...` resolves because its own folder is first on sys.path when it runs
    if str(ROOT / "vault" / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "vault" / "tools"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="emit-guard-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        agents = self.root / "vault" / "agents"
        agents.mkdir(parents=True)
        for name, party in (("orpheus-entry", "c387a949"), ("talos-entry", "34cf0f1c")):
            (agents / f"{name}.md").write_text(f"---\nuid: x{name[:6]}\nparty_uid: {party}\n---\nbody\n", encoding="utf-8")
        self.registry = self.root / ".tropo-studio" / "registries" / "agent-registry.yaml"
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(REGISTRY, encoding="utf-8")
        self.emit = load(EMIT, "emit_under_test")
        self.emit.AGENTS_DIR = agents
        self.emit.AGENT_REGISTRY = self.registry

    def refused(self, subject):
        try:
            self.emit._guard_subject_axis(MESSAGE, subject)
        except ValueError as exc:
            return str(exc)
        return None


class TheAddressGuard(Fixture):
    def test_a_message_to_a_crew_badge_is_refused(self):
        for badge in ("3af03085", "d79e1fa7"):
            with self.subTest(badge=badge):
                said = self.refused(badge)
                self.assertIsNotNone(said, "the guard accepted an administrative badge no drain reads: %s" % badge)
                self.assertIn("PARTY UID", said)

    def test_a_message_to_the_party_uid_is_accepted(self):
        for party in ("c387a949", "34cf0f1c"):
            with self.subTest(party=party):
                self.assertIsNone(self.refused(party))

    def test_mike_whose_badge_is_his_party_uid_is_still_addressable(self):
        self.assertIsNone(self.refused("7b921d17"))

    def test_an_agent_with_no_party_uid_on_its_row_keeps_its_key(self):
        self.assertIsNone(self.refused("0ed7540d"), "a dormant agent has no other id: its key must stay addressable")

    def test_a_twelve_hex_party_uid_on_a_row_is_collected(self):
        self.assertIsNone(self.refused("112233445566"))
        self.assertIsNotNone(self.refused("aabbccddeeff"), "the badge of that row is not the address")

    def test_a_malformed_party_uid_does_not_make_the_row_vanish(self):
        self.assertIsNone(self.refused("5e5e5e5e"))

    def test_the_refusal_lists_the_addresses_and_none_of_the_refused_badges_among_them(self):
        said = self.refused("3af03085")
        self.assertIsNotNone(said, "premise: the badge is refused, so there is a refusal to read")
        listed = said.split("Registered party UIDs:")[1]
        self.assertIn("c387a949", listed)
        self.assertNotIn("3af03085", listed)
        self.assertNotIn("d79e1fa7", listed)

    def test_a_broadcast_and_a_missing_subject_still_pass(self):
        self.emit._guard_subject_axis("tropo.broadcast.crew", "3af03085")
        self.emit._guard_subject_axis(MESSAGE, None)

    def test_an_unreadable_registry_and_empty_entries_still_fail_open(self):
        self.registry.write_text("agents: [not a mapping", encoding="utf-8")
        for path in (self.emit.AGENTS_DIR).glob("*.md"):
            path.unlink()
        try:
            got = self.emit._registered_party_uids()
            self.emit._guard_subject_axis(MESSAGE, "deadbeef")
        except Exception as exc:     # the guard promises to fail open: a crash is an assertion failure here, not an error
            self.fail("an unparseable registry crashed the guard instead of failing open: %r" % exc)
        self.assertIsNone(got)


class TheSenderSideAndTheValidatorShareTheDefinition(Fixture):
    def test_an_agent_cannot_send_as_a_badge(self):
        with self.assertRaises(ValueError):
            self.emit._guard_party_axis(MESSAGE, "/agents/talos", "d79e1fa7")
        self.emit._guard_party_axis(MESSAGE, "/agents/talos", "34cf0f1c")

    def test_the_validators_check_22_reader_agrees_with_the_guard(self):
        validators = load(VALIDATORS, "validators_under_test")
        self.assertEqual(self.emit._registered_party_uids(), validators._registered_party_uids(self.root),
                         "the emit guard and Check 22 disagree on what a party uid is")


class TheUidShapeAuthority(Fixture):
    """A220's should-fix on the f0153fc140fd gate: the registry readers hand-wrote the uid shape (`[0-9a-f]{8}(?:[0-9a-f]{4})?`, three
    sites) instead of calling the shared admission predicate, `governed_path.is_governed_uid_shape` ("local hex-length literals die
    here"). A width added to the mint history would then reach every reader but these. The data would not show it, because today's
    widths agree, so these tests move the AUTHORITY: they patch the predicate the module imports and require each reader to follow it.

    The registry below carries a 16-hex width no current shape accepts, in three roles, so each hand-written site is exercised alone: a
    badge whose party_uid is 16-hex (the party must be collected, the badge must not), a dormant row keyed by 16-hex (its key is its only
    id), and the same dormant row resolved by name."""

    WIDE_BADGE = "bad9e000"
    WIDE_PARTY = "0123456789abcdef"
    WIDE_DORMANT = "fedcba9876543210"

    def setUp(self):
        super().setUp()
        self.registry.write_text(REGISTRY + (
            "  %s:\n    class: crew\n    party_uid: %s\n    name: Wide\n"
            "  %s:\n    class: crew\n    name: WideDormant\n" % (self.WIDE_BADGE, self.WIDE_PARTY, self.WIDE_DORMANT)), encoding="utf-8")

    def widen(self):
        """The authority gains a 16-hex width. Everything else it accepts stays accepted."""
        real = self.emit.is_governed_uid_shape
        self.emit.is_governed_uid_shape = lambda value: (
            (isinstance(value, str) and len(value) == 16 and all(c in "0123456789abcdef" for c in value)) or real(value))

    def test_a_row_whose_party_uid_has_a_width_the_authority_accepts_contributes_the_party_and_not_the_badge(self):
        self.widen()
        got = self.emit._registered_party_uids()
        self.assertIn(self.WIDE_PARTY, got, "the party_uid check does not follow the shared authority")
        self.assertNotIn(self.WIDE_BADGE, got, "a badge stood in for a party_uid the authority accepts")

    def test_a_dormant_row_keyed_by_a_width_the_authority_accepts_keeps_its_key(self):
        self.widen()
        self.assertIn(self.WIDE_DORMANT, self.emit._registered_party_uids(), "the key check does not follow the shared authority")

    def test_the_identity_resolver_follows_the_authority(self):
        self.widen()
        try:
            got = self.emit._resolve_identity_by_name("WideDormant")
        except SystemExit as exc:
            self.fail("the resolver gave up (exit %s) on a row the shared authority accepts" % exc.code)
        self.assertEqual(self.WIDE_DORMANT, got)

    def test_when_the_authority_refuses_everything_no_registry_row_is_collected(self):
        """The mirror image: a literal still accepts what the authority has stopped accepting."""
        self.emit.is_governed_uid_shape = lambda value: False
        self.assertEqual({"c387a949", "34cf0f1c"}, self.emit._registered_party_uids(),
                         "only the unified entries (read by the shared pattern) may contribute")


class OnTheRealTree(unittest.TestCase):
    """The task's own verification (f0153fc140fd): the guard refuses the three entity keys Vela measured and Talos's, and accepts the
    principals. It reads the real registry, so it states what is true of this Studio today."""

    def test_the_entity_badges_are_refused_and_the_principals_accepted(self):
        emit = load(EMIT, "emit_real")
        registry = ROOT / ".tropo-studio" / "registries" / "agent-registry.yaml"
        self.assertTrue(registry.is_file(), "premise: the real registry is present, so this test reads something")
        for badge in ("3af03085", "aa11f9ce", "7ddf4814", "d79e1fa7"):         # Orpheus, Metis, Argus, Talos badges
            with self.subTest(badge=badge):
                self.assertRaises(ValueError, emit._guard_subject_axis, MESSAGE, badge)
        principals = ("085bd59a", "34cf0f1c", "7c017d1f", "9392e829", "c387a949", "cdf9b3ad", "d70ae4cb", "e97ac0ae")
        for party in principals + ("7b921d17",):                                 # the eight agents, and Mike
            with self.subTest(party=party):
                emit._guard_subject_axis(MESSAGE, party)

    def test_the_two_readers_agree_on_the_real_tree(self):
        emit = load(EMIT, "emit_real_parity")
        validators = load(VALIDATORS, "validators_real_parity")
        self.assertEqual(emit._registered_party_uids(), validators._registered_party_uids(ROOT))


if __name__ == "__main__":
    unittest.main(verbosity=2)
