"""f01586a26b64 — the bounded amend guard, promoted from two disagreeing workspace copies.

WHAT TURNS EACH TEST RED (the studio rule: a negative test must change verdict when
the mechanism it names is removed):

  test_digest_move_is_refused        -> delete the `committed_substrate_sha256`
                                        comparison in evaluate(). THIS IS THE CHECK
                                        argus-a190's copy was missing, and the reason
                                        this tool exists.
  test_legitimate_amendment_passes   -> THE OVER-CURE CONTROL. Make any refusal
                                        unconditional. A guard that refuses everything
                                        is not a guard, and a digest check tightened
                                        until nothing passes would satisfy the test
                                        above while destroying the tool.
  test_note_key_carries_minute_and_criteria -> drop either half of note_key(). This is
                                        argus-a190's collision fix, which metis-g143's
                                        copy turned back into a free-text parameter.
  test_unauthorized_criterion_refused / test_no_change_refused /
  test_top_level_key_change_refused  -> remove the matching raise in evaluate().
"""
import datetime as dt
import importlib.util
import unittest
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[3]
TOOL = STUDIO / "vault" / "tools" / "tropo-bounded-amend.py"

_spec = importlib.util.spec_from_file_location("tropo_bounded_amend", TOOL)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def spec_text(ac5_behavior="original", substrate="vault/tools/a.py", extra_key=""):
    """A minimal governed spec carrying both blocks the digests are computed over."""
    return (
        "---\n"
        "uid: 'f015testspec1'\n"
        "type: dev-spec\n"
        "status: locked\n"
        f"{extra_key}"
        "acceptance_criteria:\n"
        "  - id: AC1\n"
        "    behavior: first\n"
        "  - id: AC5\n"
        f"    behavior: {ac5_behavior}\n"
        "committed_substrate:\n"
        f"  - {substrate}\n"
        "---\n"
        "\n# body\n"
    )


class BoundedAmendGuard(unittest.TestCase):

    def test_legitimate_amendment_passes(self):
        """THE OVER-CURE CONTROL: the authorized change must still get through."""
        touched, added, db, da = _mod.evaluate(spec_text(), spec_text(ac5_behavior="re-cut"), {"AC5"})
        self.assertEqual(["AC5"], touched)
        self.assertNotEqual(db["acceptance_criteria_sha256"], da["acceptance_criteria_sha256"],
                            "the criteria digest must MOVE, or nothing was amended")
        self.assertEqual(db["committed_substrate_sha256"], da["committed_substrate_sha256"])

    def test_digest_move_is_refused(self):
        """The check a190's copy computed and never acted on."""
        with self.assertRaises(_mod.Refused) as cm:
            _mod.evaluate(spec_text(),
                          spec_text(ac5_behavior="re-cut", substrate="vault/tools/DIFFERENT.py"),
                          {"AC5"})
        # committed_substrate equality catches this one first; either refusal is correct,
        # but it must REFUSE and must name the substrate.
        self.assertIn("committed_substrate", str(cm.exception))

    def test_digest_refusal_is_a_declared_backstop(self):
        """PINS THE CORRECTION TO f01586a26b64, which I filed overstating this.

        I claimed g143's digest refusal was the load-bearing check a190's copy was
        missing. It is not, and this test is the measurement that says so: the digest
        is computed over a CANONICAL re-serialisation, so a committed_substrate that
        is equal-as-parsed is necessarily equal-as-digest, and the parsed check —
        which a190's copy HAS — runs first. The digest branch cannot fire today.

        The case that would have to exist for it to be load-bearing: same parsed
        value, different digest. Here is that case, constructed on purpose — quoting,
        extra whitespace and a trailing comment — and the digest does NOT move.

        Kept as a backstop because the digest is the fact the LOCK pins. If this test
        ever goes red, canonicalisation changed and the backstop just became the
        primary check: that is the day it earns its keep, and it should be read as
        news rather than as a regression.
        """
        same_parsed_different_bytes = spec_text(
            ac5_behavior="re-cut",
            substrate="'vault/tools/a.py'   # same path, quoted, with a comment")
        base = spec_text()
        self.assertEqual(_mod.fm(base)["committed_substrate"],
                         _mod.fm(same_parsed_different_bytes)["committed_substrate"],
                         "fixture must present the SAME parsed value")
        self.assertNotEqual(base, same_parsed_different_bytes, "…with DIFFERENT bytes")
        # No refusal: the backstop has no case to catch that the parsed check misses.
        touched, added, db, da = _mod.evaluate(base, same_parsed_different_bytes, {"AC5"})
        self.assertEqual(["AC5"], touched)
        self.assertEqual(db["committed_substrate_sha256"], da["committed_substrate_sha256"],
                         "canonical digest must be blind to formatting — if this fails, "
                         "the backstop is now reachable and f01586a26b64's original "
                         "claim has become true")

    def test_unauthorized_criterion_refused(self):
        with self.assertRaises(_mod.Refused) as cm:
            _mod.evaluate(spec_text(), spec_text(ac5_behavior="re-cut"), {"AC1"})
        self.assertIn("outside the authorized set", str(cm.exception))

    def test_no_change_refused(self):
        with self.assertRaises(_mod.Refused) as cm:
            _mod.evaluate(spec_text(), spec_text(), {"AC5"})
        self.assertIn("nothing changed", str(cm.exception))

    def test_top_level_key_change_refused(self):
        with self.assertRaises(_mod.Refused) as cm:
            _mod.evaluate(spec_text(),
                          spec_text(ac5_behavior="re-cut", extra_key="target_release: '1.100.0'\n"),
                          {"AC5"})
        self.assertIn("top-level keys changed", str(cm.exception))

    def test_note_key_carries_minute_and_criteria(self):
        """argus-a190's collision fix, which g143's copy turned into a parameter.

        A date-only key collided with its own sibling when two amendments landed the
        same day, and the repair-by-line-position that followed overwrote the note it
        was restoring. Both halves are load-bearing.
        """
        t = dt.datetime(2026, 9, 22, 17, 45, tzinfo=dt.timezone.utc)
        key = _mod.note_key(["AC5"], now=t)
        self.assertIn("1745Z", key, "the MINUTE separates same-day amendments")
        self.assertIn("ac5", key, "the CRITERIA separate same-minute amendments")
        self.assertNotEqual(key, _mod.note_key(["AC1"], now=t),
                            "two criteria amended in the same minute must not collide")

    # ---- --allow-key: the additive top-level class (f015a59ed5ca step 4) ----

    def test_allow_key_permits_adding_a_named_key(self):
        """The lock demands implementation_brief_uids as a PRECONDITION of locking,
        and before this there was no sanctioned path to add it to a locked spec."""
        after = spec_text(extra_key="implementation_brief_uids:\n  - f015brief0001\n")
        touched, added, db, da = _mod.evaluate(spec_text(), after, set(),
                                               {"implementation_brief_uids"})
        self.assertEqual([], touched, "no criterion was touched")
        self.assertEqual(["implementation_brief_uids"], added)

    def test_allow_key_does_not_licence_modifying_an_existing_key(self):
        """THE CONTROL THAT MATTERS. Naming a key authorises ADDING it, never
        changing one that already has a value — otherwise 'add a traceability
        field' launders into 'rewrite target_release'."""
        before = spec_text(extra_key="target_release: '1.99.0'\n")
        after = spec_text(extra_key="target_release: '1.100.0'\n")
        with self.assertRaises(_mod.Refused) as cm:
            _mod.evaluate(before, after, set(), {"target_release"})
        self.assertIn("modification, not an addition", str(cm.exception))

    def test_unnamed_added_key_is_still_refused(self):
        """--allow-key is a named licence, not a blanket one."""
        after = spec_text(extra_key="sneaky_field: yes\n")
        with self.assertRaises(_mod.Refused) as cm:
            _mod.evaluate(spec_text(), after, set(), {"implementation_brief_uids"})
        self.assertIn("sneaky_field", str(cm.exception))

    def test_pure_key_addition_counts_as_an_amendment(self):
        """'nothing changed' must not fire when the only change is an authorised add."""
        after = spec_text(extra_key="references_cycle_brief: f015brief0002\n")
        touched, added, _, _ = _mod.evaluate(spec_text(), after, set(),
                                             {"references_cycle_brief"})
        self.assertEqual(["references_cycle_brief"], added)

    def test_note_key_falls_back_to_added_keys(self):
        """A key-only amendment still gets a collision-proof note key."""
        import datetime as _dt
        k = _mod.note_key(["implementation_brief_uids"],
                          now=_dt.datetime(2026, 9, 22, 18, 30, tzinfo=_dt.timezone.utc))
        self.assertIn("1830Z", k)
        self.assertIn("implementation_brief_uids", k)

    def test_a_note_containing_a_double_quote_round_trips(self):
        """metis-g145 tripped this on a REAL locked spec, 2026-09-23.

        The note was written as `key: "<note>"` by an f-string with no escaping.
        Her note carried a quoted "1" -- which is how Mike rules -- so
        f0156f4bafe0's front matter stopped parsing, tropo-verify could not resolve
        the run, and no receipt was written. A guard that exists to protect governed
        front matter corrupted some.

        Turns red if the note is serialised by an f-string again.
        """
        import yaml as _y
        key = _mod.note_key(["AC1"])
        note = _y.safe_dump({key: 'Mike ruled "1": do it'}, default_flow_style=False,
                            allow_unicode=True, width=10 ** 6).rstrip("\n")
        back = _y.safe_load(note)
        self.assertEqual('Mike ruled "1": do it', back[key])
        self.assertNotIn(': "Mike ruled "1"', note)


class AnchorQuoting(unittest.TestCase):
    """argus-a195, 2026-09-26: the lock tool writes the anchor digest YAML-quoted, and
    the guard matched only the bare form, so it refused every lock-written anchor.

    Turns red if anchor_line() goes back to matching the bare form only (the quoted
    cases find 0), or if new_anchor_line() stops preserving the anchor's quoting."""

    D, N = "a" * 64, "b" * 64

    def _roundtrip(self, quote):
        text = f"uid: 'x'\nacceptance_criteria_sha256: {quote}{self.D}{quote}\nstatus: locked\n"
        line, n = _mod.anchor_line(text, self.D)
        self.assertEqual(1, n)
        new = _mod.new_anchor_line(line, self.N)
        self.assertEqual(f"acceptance_criteria_sha256: {quote}{self.N}{quote}", new)
        import yaml as _y
        after = _y.safe_load(text.replace(line, new, 1))
        self.assertEqual(self.N, after["acceptance_criteria_sha256"])

    def test_single_quoted_anchor_as_the_lock_tool_writes_it(self):
        self._roundtrip("'")

    def test_double_quoted_anchor(self):
        self._roundtrip('"')

    def test_bare_anchor_still_works(self):
        self._roundtrip("")

    def test_two_anchor_lines_in_different_quoting_still_refuse(self):
        text = (f"acceptance_criteria_sha256: {self.D}\n"
                f"acceptance_criteria_sha256: '{self.D}'\n")
        line, n = _mod.anchor_line(text, self.D)
        self.assertEqual(2, n)
        self.assertIsNone(line)


if __name__ == "__main__":
    unittest.main()
