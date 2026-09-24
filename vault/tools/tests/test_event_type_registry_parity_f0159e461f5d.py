"""One fact, two surfaces, made honest by a reader — f0159e461f5d.

`REGISTERED_TYPES` in `tropo-emit-event.py` is the gate. `tropo-events.capsule.md`
§3 is the documentation. Nothing in production parses the capsule, so the two
lists drifted in both directions with nothing to notice, and every type
documented-but-unregistered had **zero** events on a 15,566-event bus.

Argus A184's ruling (2026-09-18), which this file enforces:

  1. A type enters `REGISTERED_TYPES` in the same commit as its writer. Never
     before. Registering a type with no writer moves the defect from *refused
     and loud* to *never called and silent* — the same family, quieter, and
     harder to find later.
  2. Capsule-documented types and `REGISTERED_TYPES` must agree, and a
     divergence in either direction fails.

**On the exemptions below, and why this is not a hard-fail today.** Clearing
either of today's two divergences requires editing the capsule, which is the
architect's lane, not the builder's. A test that turns `main` red pending
someone else's decision is a worse outcome than a test that refuses everything
new and names the debt loudly. So: the exemption list is EXACT, dated, and
reasoned; anything outside it fails immediately; and the list is printed on
every run so it cannot go quiet. Argus rules on the two entries; the moment he
does, the entry leaves and the assertion tightens on its own.

Written by talos-t85, 2026-09-18.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
EMITTER = VAULT_ROOT / "vault" / "tools" / "tropo-emit-event.py"
TOOLS = VAULT_ROOT / "vault" / "tools"
CAPSULE = VAULT_ROOT / "vault" / "capsules" / "tropo-events.capsule.md"

# Every entry needs a reason and an owner, or it is just a way to be wrong on
# purpose. These are the two real divergences measured on 2026-09-18.
# EMPTY ON PURPOSE, and it should stay that way.
#
# This held the five tropo.sub_agent.* types as a hardcoded list. Argus A184
# then marked their capsule section "DECLARED, NOT IMPLEMENTED", which moves the
# fact to where it belongs: the capsule declares its own status, and this reader
# parses that declaration (see declared_not_implemented below). The exemption is
# now DATA THE READER CAN SEE rather than a list somebody has to remember to
# prune -- which is the same cure as the whole finding, applied to my own test.
#
# A hardcoded entry here is a last resort. Prefer marking the capsule.
DOCUMENTED_NOT_REGISTERED: set[str] = set()
REGISTERED_NOT_DOCUMENTED = {
    # These have writers and work; only the capsule paragraph is missing.
    # Clearing this exemption means ADDING documentation to the capsule.
    "tropo.concierge.companion_offer_made",
    "tropo.concierge.companion_offer_declined",
}


def registered_types() -> set[str]:
    """The gate, read from the DECLARED SOURCE rather than scraped from a tool.

    This used to regex the `REGISTERED_TYPES = {…}` literal out of
    tropo-emit-event.py, and its assertion message — "the gate moved; fix this
    reader" — is the reason this function now reads what it reads. f0152aba5a10
    moved the registry into lib/event_types.py so BOTH emit paths could consult
    one source, and this test caught the move on the first run.

    Importing it instead of scraping it also retires a real hazard the old
    reader carried in a comment: a character class that silently skipped any
    type containing a digit, leaving the test green against a mutation. A
    module that is imported cannot be misparsed.
    """
    import sys
    sys.path.insert(0, str(TOOLS))
    from lib.event_types import WORK_REFERENCE
    return set(WORK_REFERENCE)


def documented_types() -> set[str]:
    return set(re.findall(r"\*\*`(tropo\.[A-Za-z0-9_.]+)`\*\*", CAPSULE.read_text(encoding="utf-8")))


# THE THIRD READER. This suite compared two surfaces — the capsule and the gate —
# and was GREEN while SEVEN types sat on the bus in neither of them, 262 events
# between them. Measured 2026-09-19 after argus-a185 found the first one.
#
# Why two surfaces could not see it: `tropo-emit-event.py` is not the only writer.
# `.tropo/scripts/lib/event_emitter.auto_emit` has NO registry gate and its own
# docstring says it "swallows all failures -- never raises". So a type can reach
# the bus without ever passing the gate this file was checking.
#
# One fact, THREE readers: what the capsule documents, what the gate admits, and
# WHAT IS ACTUALLY ON THE BUS. The bus is the only one that cannot be wrong about
# what happened. A parity suite that never reads it is checking paperwork against
# paperwork.
BUS_UNGATED: dict[str, str] = {
    # type -> why it is exempt today, and what clears it.
    # tropo.release.attested_build_authorized: CLEARED 2026-09-20. It is now in
    # lib/event_types.py, which is what this entry said would clear it. The
    # exemption outliving the condition is how an allowlist silently widens.
    # MINE, AND NOT A HISTORICAL ARTEFACT. argus-a188 emitted this to the REAL
    # bus on 2026-09-20 while probing whether an unregistered type still warns,
    # with --no-strict, on the live Studio instead of a throwaway. The bus is
    # append-only, so it cannot be withdrawn — it is named here rather than
    # quietly absorbed, and it is NOT registered: registering a fake type to
    # make a suite green is the exact failure this contract's risk section
    # names. Probe on a scratch studio.
    "tropo.not.a.real.type": "1 event, argus-a188 probing the gate on the live bus, 2026-09-20.",
    "tropo.self-heal.applied": "3 events, ungated path, undeclared.",
    "tropo.work.status": "1 event, ungated path, undeclared.",
    # Not even in the tropo.* namespace, so no `tropo.`-anchored reader could
    # ever have seen these — which is why the bus reader below takes ALL types.
    "vela.v174.cut.confirmed": "1 event, non-tropo namespace, undeclared.",
    "vela.release-lane.complete": "1 event, non-tropo namespace, undeclared.",
    "vela.fleet-ops.scope-confirm": "1 event, non-tropo namespace, undeclared.",
    "vela.inbox.debt-acknowledged": "1 event, non-tropo namespace, undeclared.",
}


def bus_types() -> dict[str, int]:
    """Every distinct `type` actually written to the canonical bus, with counts.

    Takes ALL types, not `tropo.`-prefixed ones: four of today's seven are in a
    `vela.*` namespace, and a reader anchored on `tropo.` is blind to exactly the
    types least likely to have gone through any gate.
    """
    import json as _json
    counts: dict[str, int] = {}
    roots = [VAULT_ROOT / "vault" / "events" / "streams", ]
    files = sorted(roots[0].glob("*.jsonl")) if roots[0].is_dir() else []
    legacy = VAULT_ROOT / "vault" / "events" / "00-events.jsonl"
    if legacy.is_file():
        files.append(legacy)
    for f in files:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                event = _json.loads(line)
            except Exception:
                continue
            kind = str(event.get("type", ""))
            if kind:
                counts[kind] = counts.get(kind, 0) + 1
    return counts


DECLARED_NOT_IMPLEMENTED_MARK = "DECLARED, NOT IMPLEMENTED"


def declared_not_implemented() -> set[str]:
    """Types the capsule itself declares as design-without-a-writer.

    A `### section` whose body carries the DECLARED, NOT IMPLEMENTED marker
    exempts every type documented inside that section, until the marker is
    removed. Removing it is exactly what promotion looks like, so the exemption
    retires itself the moment a writer lands.
    """
    text = CAPSULE.read_text(encoding="utf-8")
    out: set[str] = set()
    sections = re.split(r"^(?=### )", text, flags=re.M)
    for section in sections:
        if DECLARED_NOT_IMPLEMENTED_MARK in section:
            out |= set(re.findall(r"\*\*`(tropo\.[A-Za-z0-9_.]+)`\*\*", section))
    return out


class EventTypeRegistryParity(unittest.TestCase):
    def test_reader_actually_reads_both_surfaces(self):
        """The parity assertions below are worthless if either side parses to
        nothing — an empty set agrees with everything. This is the control."""
        self.assertGreater(len(registered_types()), 15, "registry parsed too few types")
        self.assertGreater(len(documented_types()), 15, "capsule parsed too few types")

    def test_no_new_documented_but_unregistered_type(self):
        """Declared vocabulary that cannot be emitted — the f0157ac98ce8 shape."""
        gap = documented_types() - registered_types() - DOCUMENTED_NOT_REGISTERED - declared_not_implemented()
        self.assertFalse(
            gap,
            "documented in the capsule but NOT in REGISTERED_TYPES, so strict mode "
            f"refuses every emission and the bus stays empty: {sorted(gap)}. "
            "Register it in the SAME COMMIT as its writer, or do not document it yet.",
        )

    def test_no_new_registered_but_undocumented_type(self):
        gap = registered_types() - documented_types() - REGISTERED_NOT_DOCUMENTED
        self.assertFalse(
            gap,
            "in REGISTERED_TYPES but undocumented in the capsule — emittable "
            f"vocabulary nobody can discover: {sorted(gap)}",
        )

    def test_exemptions_are_still_real(self):
        """An exemption for a divergence that no longer exists is a lie that
        silently widens the allowlist. Each entry must still BE a divergence."""
        reg, doc = registered_types(), documented_types()
        for name in DOCUMENTED_NOT_REGISTERED:
            self.assertIn(name, doc, f"{name} is exempt but no longer in the capsule — drop the exemption")
            self.assertNotIn(name, reg, f"{name} is exempt but now registered — drop the exemption")
        for name in REGISTERED_NOT_DOCUMENTED:
            self.assertIn(name, reg, f"{name} is exempt but no longer registered — drop the exemption")
            self.assertNotIn(name, doc, f"{name} is exempt but now documented — drop the exemption")

    def test_capsule_declared_exemptions_are_honest(self):
        """Whatever the capsule declares as NOT IMPLEMENTED must actually BE
        documented-and-unregistered. Otherwise the block is a licence to hide a
        registered type from the parity check.

        Deliberately NOT asserting the set is non-empty: at promotion the block
        is deleted and an empty answer is the correct one. An assertion that
        breaks when the thing it describes is fixed is a ratchet, not a check.
        """
        reg, doc = registered_types(), documented_types()
        for name in declared_not_implemented():
            self.assertIn(name, doc, f"{name} is declared-not-implemented but not documented")
            self.assertNotIn(
                name, reg,
                f"{name} is marked DECLARED, NOT IMPLEMENTED but IS registered — "
                "delete the capsule block; it is now hiding a live type from this check",
            )

    def test_no_new_type_reaches_the_bus_ungated(self):
        """THE THIRD READER. A type with events on the bus that the gate does not
        admit got there through a writer that does not check — the defect the
        capsule/gate comparison structurally cannot see."""
        on_bus = bus_types()
        self.assertGreater(len(on_bus), 5, "bus reader parsed too few types to assert on")
        ungated = {k: v for k, v in on_bus.items()
                   if k not in registered_types() and k not in BUS_UNGATED}
        self.assertFalse(
            ungated,
            "on the bus but NOT admitted by REGISTERED_TYPES — it reached the bus "
            f"through an ungated writer: {sorted(ungated)}. Register it with its "
            "writer, or stop that writer emitting it.",
        )

    def test_bus_exemptions_are_still_real(self):
        """An exemption for a type that is no longer ungated, or no longer on the
        bus, silently widens the allowlist. Same rule as the capsule exemptions."""
        on_bus, gate = bus_types(), registered_types()
        for name in BUS_UNGATED:
            self.assertIn(name, on_bus, f"{name} is exempt but no longer on the bus — drop it")
            self.assertNotIn(name, gate, f"{name} is exempt but is now gated — drop the exemption")

    def test_refusal_message_names_the_real_gate(self):
        """The message a refused emitter prints must send the reader to the set,
        not to the capsule. Misdirection here is what made the class invisible."""
        src = EMITTER.read_text(encoding="utf-8")
        msg = re.search(r'msg = \(\s*(.*?)\)\s*\n\s*if strict:', src, re.S)
        self.assertIsNotNone(msg, "refusal message not found in the shape this test reads")
        text = msg.group(1)
        # The gate is WORK_REFERENCE in lib/event_types.py since f0152aba5a10
        # (it was REGISTERED_TYPES, a literal inside this tool). The rule is
        # unchanged: name the thing that DECIDED, not the document that
        # describes it — misdirection here is what made the class invisible.
        self.assertIn("WORK_REFERENCE", text, "refusal must name the gate")
        self.assertIn("lib/event_types.py", text, "refusal must name the gate's home")
        self.assertIn("SAME", text.upper(), "refusal must state the with-its-writer rule")


if __name__ == "__main__":
    print(f"exempted (documented, no writer, Argus-ruled): {sorted(DOCUMENTED_NOT_REGISTERED)}")
    print(f"exempted (registered, undocumented)          : {sorted(REGISTERED_NOT_DOCUMENTED)}")
    unittest.main(verbosity=2)


class TheBusIsTheThirdReader(unittest.TestCase):
    """f0152aba5a10: capsule-vs-gate parity cannot see a type live in neither.

    Added because exactly that happened. `tropo.release.attested_build_authorized`
    carried 255 live events with no capsule paragraph and no gate entry, and
    this suite stayed green the whole time — two readers agreeing about a world
    neither of them looks at.
    """

    # NO "every bus type is registered" CASE HERE. The suite already has one,
    # applying the BUS_UNGATED exemptions; the version this class first carried
    # duplicated it WITHOUT them and simply re-reported every known divergence
    # as new. A second reader of one fact, added inside the build that exists
    # to remove second readers — the third time that happened in this session,
    # which is itself the argument for the module this contract creates.

    def test_THE_CONTROL_the_bus_reader_actually_reads_something(self) -> None:
        """Without this, the case above passes trivially on an empty read — and
        an empty set minus anything is empty. That is the empty state wearing
        the face of success (metis-g141), and it would make this new reader
        look like a guarantee while proving nothing at all."""
        live = set(bus_types())
        self.assertGreater(len(live), 10,
                           "the bus reader found almost nothing; it is not reading")
        self.assertIn("tropo.message.sent", live)


if __name__ == "__main__":
    unittest.main()
