#!/usr/bin/env python3
"""F1 (f01534a55e2b) — claim selection, receipt parity, qualification, preflight.

The contract names its own verify commands, and they are the shape of this
file rather than a description of it:

    python3 -B vault/tools/tests/test_release_claims_f1.py ClaimSelection -v
    python3 -B vault/tools/tests/test_release_claims_f1.py ReceiptParity -v
    python3 -B vault/tools/tests/test_release_claims_f1.py FirstRunQualification -v
    python3 -B vault/tools/tests/test_release_claims_f1.py PreflightContract -v
    python3 -B vault/tools/tests/test_release_claims_f1.py ReleaseComposition -v
    python3 -B vault/tools/tests/test_release_claims_f1.py ComposedPath -v

Each AC's command selects ONE class by name, so the classes are the units the
contract is proven in and must keep these names. Run directly, not through the
studio runner, which is why this file puts `vault/tools` on sys.path itself.
"""

from __future__ import annotations

import importlib.util
import inspect
import collections
import json
import types
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TOOLS = STUDIO_ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import fast_yaml  # noqa: E402
from lib import release_legs  # noqa: E402
from lib import release_verify as rv  # noqa: E402

# The per-step case mixins. Each is a MIXIN, not a TestCase: it carries the
# cases and this file supplies the name the contract's own verify command
# selects, so `... test_release_claims_f1.py ClaimSelection -v` runs the
# step's cases beside the ones authored here rather than a second set
# somewhere else. Each mixin file stays runnable on its own and composes the
# same class under its __main__ guard, so a green run there and a green run
# here are the same tests.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from f1_s3_cases import ClaimSelectionLockCases  # noqa: E402
from f1_s4_cases import ReceiptParityWriterCases  # noqa: E402
from f1_s5_cases import PolicyOverlayCases  # noqa: E402
from f1_s5b_cases import LegsAndProduceKeyCases  # noqa: E402
from f1_s7_cases import ReleaseCompositionCases  # noqa: E402
from f1_s9_cases import PreflightContractCases  # noqa: E402
from f1_s13_cases import AdoptionCases  # noqa: E402

ALL_FOUR = set(rv.INSTRUMENTS)


# ---------------------------------------------------------------------------
# The world these tests read back.
#
# F1 §3 qualifies an instrument contract on "the canonical run journal plus
# resolvable execution evidence and independent verification", so the fixtures
# below are COPIES of the two releases this Studio actually ran — not dicts
# shaped like them. A hand-built dict proves the ledger accepts the shape its
# author had in mind; a copy of f015fe026fe7 and of run.jsonl proves it accepts
# the shape the Studio wrote, which is the only shape that will ever arrive.
#
# Every copy lands in a throwaway directory. Nothing here writes to vault/.
# ---------------------------------------------------------------------------

VAULT_FILES = STUDIO_ROOT / "vault" / "files"
PIPELINE_RUNS = STUDIO_ROOT / "vault" / "pipeline-runs"

#: v1.95: the release-harness ran agent-mode against candidate #3 and passed
#: (run.jsonl row 76, evidence f015fe026fe7), the founder ran the external test
#: (rows 92/100, artifact external-test-result.md) and three personas walked the
#: box (rows 104/109, evidence f0152fdb44ff).
V195_RUN_DIR = PIPELINE_RUNS / "release-pipeline-f015af4a6a0a-2026-09-05"
#: v1.96: the release-harness was SKIPPED with Mike's signed authorization
#: (rows 75-78 and 93). §3: a skipped row does not qualify anything.
V196_RUN_DIR = PIPELINE_RUNS / "release-pipeline-f0159c8504a2-2026-09-08"

HARNESS_EVIDENCE_UID = "f015fe026fe7"
COLD_WALK_EVIDENCE_UID = "f0152fdb44ff"
#: The governed note the v1.95 external-test receipt cites. Copied so the
#: harness resolver, pointed at it, refuses on OWNERSHIP rather than on absence.
EXTERNAL_TEST_EVIDENCE_UID = "f015ab052267"
V195_RUN_UID = "f015af4a6a0a"
V195_CANDIDATE = "97c2aa1d4e48bb6b1192580cf89522597f9e3ea26dbfd5c70146ff9ff09ef334"


def _load_tool(module_name: str, filename: str):
    """Import a dash-named production tool so tests drive the real thing."""
    spec = importlib.util.spec_from_file_location(module_name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


#: The REAL harness evidence resolver (`resolve_evidence`, :162-215). §3 says
#: "Code must check the evidence it cites"; this is the code that already does
#: it for the harness, so the ledger is tested against it rather than against a
#: reimplementation that could agree with the ledger and with nothing else.
HARNESS_CHECKER = _load_tool("f1_harness_receipt_checker",
                             "tropo-check-harness-receipt.py")


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.index("\n---", 3)
    return fast_yaml.safe_load(text[4:end]) or {}


class CopiedEvidence:
    """A throwaway studio holding real copies of a release's journal + evidence."""

    def __init__(self, run_dir: Path, uids=(), artifacts=("external-test-result.md",)):
        self.root = Path(tempfile.mkdtemp(prefix="f1-evidence-"))
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        shutil.copy2(run_dir / "run.jsonl", self.run_dir / "run.jsonl")
        for uid in uids:
            shutil.copy2(VAULT_FILES / f"{uid}.md", self.files / f"{uid}.md")
        for name in artifacts:
            source = run_dir / name
            if source.exists():
                shutil.copy2(source, self.run_dir / name)

    # -- reading the copies back -------------------------------------------

    def events(self) -> list:
        return [json.loads(line) for line
                in (self.run_dir / "run.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()]

    def read_entry(self, uid: str):
        """The reader `tropo-check-harness-receipt.py:resolve_evidence` expects."""
        path = self.files / f"{uid}.md"
        if not path.exists():
            return None
        return {"uid": uid, "frontmatter": _frontmatter(path)}

    def record(self, uid: str) -> dict:
        fields = dict(_frontmatter(self.files / f"{uid}.md"))
        fields.setdefault("uid", uid)
        return fields

    # -- mutating the copies (never the vault) -----------------------------

    def rewrite(self, uid: str, old: str, new: str) -> None:
        """Change a copied record, refusing unless the edit is exactly one hit."""
        path = self.files / f"{uid}.md"
        text = path.read_text(encoding="utf-8")
        hits = text.count(old)
        if hits != 1:
            raise AssertionError(f"{old!r} appears {hits}x in {uid}, expected 1")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def rewrite_artifact(self, name: str, old: str, new: str) -> None:
        """The same one-hit edit, for a run-folder artifact rather than a record.

        The external test's evidence is `file:<run_folder>/external-test-result.md`
        (bc6b17ec's own exit criterion), not a governed uid, so proving what the
        ledger does with a doctored external-test record means editing the copy
        of that file.
        """
        path = self.run_dir / name
        text = path.read_text(encoding="utf-8")
        hits = text.count(old)
        if hits != 1:
            raise AssertionError(f"{old!r} appears {hits}x in {name}, expected 1")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def add_frontmatter(self, uid: str, line: str) -> None:
        path = self.files / f"{uid}.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("---\n", f"---\n{line}\n", 1), encoding="utf-8")

    def edit_frontmatter(self, uid: str, **fields) -> None:
        """Replace or (value None) DELETE single-line frontmatter keys.

        Line-scoped and frontmatter-scoped, where `rewrite` is text-scoped: a
        key like `author` appears in the body prose of these records too, so the
        one-hit rule that makes `rewrite` safe for a value makes it unusable for
        a key. Refuses a key the record does not carry, so a rename in the
        source record fails the test rather than silently editing nothing.
        """
        path = self.files / f"{uid}.md"
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines or lines[0] != "---":
            raise AssertionError(f"{uid} has no frontmatter block")
        end = lines.index("---", 1)
        head, rest, seen, out = lines[1:end], lines[end:], set(), []
        for line in head:
            key = line.split(":", 1)[0] if ":" in line else ""
            if key in fields:
                seen.add(key)
                if fields[key] is not None:
                    out.append(f"{key}: {fields[key]}")
                continue
            out.append(line)
        missing = sorted(set(fields) - seen)
        if missing:
            raise AssertionError(f"{uid} carries no frontmatter {missing}")
        path.write_text("\n".join(["---"] + out + rest) + "\n", encoding="utf-8")

    def substitute_artifact(self, name: str, uid: str) -> None:
        """Deliver a GOVERNED RECORD's content as a run-folder artifact.

        The `uid:` line is dropped because a run-folder artifact carries none —
        the real external-test-result.md does not — and leaving it in would make
        the receipt's cites check refuse before the ledger ever asked what the
        record is evidence FOR, which is the question under test.
        """
        text = (self.files / f"{uid}.md").read_text(encoding="utf-8")
        kept = [line for line in text.splitlines() if not line.startswith("uid:")]
        (self.run_dir / name).write_text("\n".join(kept) + "\n", encoding="utf-8")

    def delete(self, uid: str) -> None:
        (self.files / f"{uid}.md").unlink()

    def stamp_receipt(self, instrument: str, **fields) -> None:
        """Add keys to the copied journal's receipt rows for one instrument."""
        path = self.run_dir / "run.jsonl"
        out = []
        for row in self.events():
            data = row.get("data") or {}
            if (row.get("event") == "release-verification-receipt"
                    and data.get("instrument") == instrument):
                data.update(fields)
            out.append(json.dumps(row))
        path.write_text("\n".join(out) + "\n", encoding="utf-8")

    def append_receipt(self, instrument: str, **fields) -> dict:
        """Append a LATER receipt row for one instrument, cloned from its last.

        Cloned rather than hand-built for the same reason the whole fixture is a
        copy: the row a later run would actually write is the previous one with
        a new verdict and new timestamps, and a hand-built dict proves only that
        the reader accepts the shape its author imagined.
        """
        rows = self.events()
        source = [row for row in rows
                  if (row.get("data") or {}).get("instrument") == instrument]
        if not source:
            raise AssertionError(f"no {instrument} receipt row to clone")
        clone = json.loads(json.dumps(source[-1]))
        clone["data"].update(fields)
        rows.append(clone)
        (self.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        return clone

    def destroy(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    # -- the three per-instrument evidence resolvers -----------------------

    def harness_resolver(self, receipt: dict):
        """Production resolve_evidence, then the record it resolved to."""
        resolved = HARNESS_CHECKER.resolve_evidence(receipt, self.read_entry)
        return self.record(resolved["uid"])

    def external_test_resolver(self, receipt: dict):
        """`file:<run_folder>/external-test-result.md` — bc6b17ec's own criterion."""
        path = self.run_dir / "external-test-result.md"
        if not path.exists():
            return None
        return _frontmatter(path)

    def cold_walk_resolver(self, receipt: dict):
        """The cold-boot-walk report the receipt names."""
        uid = str(receipt.get("evidence_ref") or "").strip()
        if not uid or not (self.files / f"{uid}.md").exists():
            return None
        return self.record(uid)

    def resolvers(self, **over) -> dict:
        base = {
            "release-harness": self.harness_resolver,
            "external-test": self.external_test_resolver,
            "cold-walk": self.cold_walk_resolver,
        }
        base.update(over)
        return {k: v for k, v in base.items() if v is not None}


class ClaimSelection(ClaimSelectionLockCases, unittest.TestCase):
    """AC1 — claims are declared explicitly; mixed claims select their union;
    plans predating the field keep historical behavior."""

    # -- shape -------------------------------------------------------------

    def test_patch_is_baseline_only_when_everything_is_qualified(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(sel.selected, ("full-validator",))
        self.assertEqual(set(sel.excluded), set(rv.POLICY_EXCLUDABLE))

    def test_first_minute_adds_the_founder_external_test(self):
        sel = rv.select_instruments(["first-minute"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertIn("external-test", sel.selected)
        self.assertIn("full-validator", sel.selected)
        self.assertNotIn("release-harness", sel.selected)

    def test_machinery_adds_the_three_agent_scenario(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertIn("release-harness", sel.selected)
        self.assertNotIn("external-test", sel.selected)

    def test_mixed_claims_select_the_union_not_the_stronger_one(self):
        sel = rv.select_instruments(["first-minute", "machinery"],
                                    qualified=rv.POLICY_EXCLUDABLE)
        self.assertIn("external-test", sel.selected)
        self.assertIn("release-harness", sel.selected)
        self.assertIn("full-validator", sel.selected)
        #: Metis confirmed the union in evt_5ba0ac2d3754dd4b_00000009. A
        #: max()-style reading would drop one of these.
        self.assertEqual(sel.excluded, ("cold-walk",))

    def test_declared_order_does_not_change_the_selection(self):
        a = rv.select_instruments(["machinery", "first-minute"],
                                  qualified=rv.POLICY_EXCLUDABLE)
        b = rv.select_instruments(["first-minute", "machinery"],
                                  qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(a.claims, b.claims)
        self.assertEqual(a.selected, b.selected)

    # -- the baseline is never excludable ----------------------------------

    def test_full_validator_is_selected_by_every_class(self):
        for claims in (["patch"], ["first-minute"], ["machinery"],
                       ["first-minute", "machinery"]):
            sel = rv.select_instruments(claims, qualified=rv.POLICY_EXCLUDABLE)
            self.assertIn("full-validator", sel.selected, claims)
            self.assertNotIn("full-validator", sel.excluded, claims)

    # -- refusals ----------------------------------------------------------

    def test_patch_cannot_compose_with_another_claim(self):
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.select_instruments(["patch", "machinery"])
        self.assertIn("baseline", str(caught.exception).lower())

    def test_duplicate_claims_are_invalid_shape_not_deduplicated(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.select_instruments(["machinery", "machinery"])

    def test_unknown_claim_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.select_instruments(["hotfix"])

    def test_empty_claims_refuse_rather_than_defaulting(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.select_instruments([])

    def test_a_bare_string_refuses_because_the_field_composes(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.select_instruments("machinery")

    # -- historical --------------------------------------------------------

    def test_plan_without_the_field_keeps_all_four(self):
        sel = rv.selection_for_plan({"uid": "abcd1234"})
        self.assertTrue(sel.historical)
        self.assertEqual(set(sel.selected), ALL_FOUR)
        self.assertEqual(sel.excluded, ())

    def test_absent_is_not_the_same_as_empty(self):
        #: Absent means "written before claims existed" and keeps four.
        #: Empty means "declared nothing", which is a refusal. Conflating them
        #: would silently re-tier every pre-F1 release.
        self.assertTrue(rv.selection_for_plan({}).historical)
        with self.assertRaises(rv.VerifyRefusal):
            rv.selection_for_plan({"release_claims": []})

    def test_plan_with_claims_is_not_historical(self):
        sel = rv.selection_for_plan({"release_claims": ["patch"]},
                                    qualified=rv.POLICY_EXCLUDABLE)
        self.assertFalse(sel.historical)

    # -- return mode -------------------------------------------------------

    def test_return_mode_defaults_to_fresh_context_and_is_labelled(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(sel.declared_return_mode, "fresh-context")
        self.assertEqual(sel.effective_return_mode, "fresh-context")

    def test_first_run_upgrades_effective_mode_to_calendar(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE,
                                    return_mode="fresh-context", first_run=True)
        self.assertEqual(sel.declared_return_mode, "fresh-context")
        self.assertEqual(sel.effective_return_mode, "calendar")

    def test_both_modes_are_bound_so_the_upgrade_is_visible(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE,
                                    first_run=True)
        payload = sel.as_dict()
        self.assertIn("declared_return_mode", payload)
        self.assertIn("effective_return_mode", payload)
        self.assertNotEqual(payload["declared_return_mode"],
                            payload["effective_return_mode"])

    def test_unknown_return_mode_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.select_instruments(["patch"], return_mode="someday")

    # -- provenance --------------------------------------------------------

    def test_every_instrument_carries_a_reason(self):
        sel = rv.select_instruments(["first-minute"], qualified=rv.POLICY_EXCLUDABLE)
        for name in rv.INSTRUMENTS:
            self.assertIn(name, sel.reasons)
            self.assertTrue(sel.reasons[name].strip(), name)

    def test_policy_version_is_bound_to_the_selection(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(sel.policy_version, rv.CLAIM_POLICY_VERSION)
        self.assertEqual(sel.as_dict()["claim_policy_version"],
                         rv.CLAIM_POLICY_VERSION)

    def test_the_policy_version_constant_is_pinned_to_a_literal(self):
        """MUTATION CONTROL, and the only one the suite could not feel.

        Every other test reads CLAIM_POLICY_VERSION on BOTH sides of its
        comparison, and the two that use a literal pin the OTHER side ('f1.0'),
        so editing the constant left 127 tests green. §1 makes this version the
        thing a frozen package is bound to, so an unnoticed edit silently
        invalidates every stored binding. One literal, so a bump is a
        deliberate, reviewed edit rather than a silent one.
        """
        self.assertEqual(rv.CLAIM_POLICY_VERSION, "f1.1")

    # -- the first-run rule is not a truthiness question (§1) ---------------

    def test_a_falsy_first_run_is_refused_rather_than_read_as_False(self):
        """MUTATION CONTROL. §1: "never a default that silently lowers
        verification."

        The guard was `first_run is False`, so every OTHER falsy value walked
        past it into `"calendar" if first_run else declared` and produced the
        fresh-context answer the contract forbids. `0` is exactly what arrives
        from JSON/YAML config, an int flag, or `first_run=len(x)`.
        """
        for value in (0, 0.0, "", [], (), {}):
            with self.subTest(first_run=value):
                with self.assertRaises(rv.VerifyRefusal) as caught:
                    rv.select_instruments(["patch"], qualified=(),
                                          first_run=value)
                self.assertIn("True, False or None", str(caught.exception))
        #: and through the dispatcher §1 names, which is where a real caller
        #: would arrive with a config-shaped value
        with self.assertRaises(rv.VerifyRefusal):
            rv.resolve_selection(plan={"release_claims": ["machinery"]},
                                 qualified=(), first_run=0)

    def test_a_truthy_non_bool_first_run_is_refused_too(self):
        #: Refused in BOTH directions on purpose: a caller that cannot say
        #: True, False or None has not answered the question, and guessing
        #: which answer it meant is the lowering §1 names. Upgrading by
        #: accident is still an accident.
        for value in (1, "yes", ["machinery"]):
            with self.subTest(first_run=value):
                with self.assertRaises(rv.VerifyRefusal):
                    rv.select_instruments(["patch"],
                                          qualified=rv.POLICY_EXCLUDABLE,
                                          first_run=value)

    # -- `qualified` has ONE meaning, module-wide (§1, §3) ------------------

    def all_unqualified_report(self):
        """`qualification_report`'s own shape for a Studio where nothing ran."""
        return {name: rv.QualificationRecord(
                    instrument=name,
                    contract_version=rv.contract_version_for(name),
                    qualified=False,
                    reason="no receipt on this journal at all")
                for name in rv.POLICY_EXCLUDABLE}

    def test_a_report_map_is_read_as_records_never_by_iterating_its_keys(self):
        """MUTATION CONTROL. §3's ledger produces a MAP; three readers
        normalized it with `{str(q).strip() for q in (qualified or ())}`, and
        iterating a mapping yields its KEYS.

        So the report that says NOTHING is qualified excluded all three
        excludable instruments from a patch release and — through the same
        key-iteration in `first_run_for` — switched the first-run rule off, both
        in the direction that verifies LESS. Measured before the fix: selected
        ('full-validator',), excluded all three, first_run False.
        """
        report = self.all_unqualified_report()
        sel = rv.select_instruments(["patch"], qualified=report)
        self.assertEqual(sel.excluded, ())
        self.assertEqual(set(sel.selected), ALL_FOUR)
        self.assertTrue(sel.first_run)
        self.assertEqual(sel.effective_return_mode, "calendar")
        #: the same map through the other two readers that key-iterated it
        self.assertTrue(rv.first_run_for(report))
        self.assertTrue(rv.historical_selection(qualified=report).first_run)
        #: and the reader itself says the set is empty, not everything
        self.assertEqual(rv.qualified_names(report), frozenset())
        #: MUTATION CONTROL (round-4 review): a Mapping that is not a dict
        #: subclass must be read the same way — `isinstance(qualified, dict)`
        #: let MappingProxyType, UserDict and ChainMap fall through to the
        #: iterable branch and key-iterate, qualifying every instrument.
        for shape in (types.MappingProxyType(report),
                      collections.UserDict(report),
                      collections.ChainMap(report)):
            with self.subTest(shape=type(shape).__name__):
                self.assertEqual(rv.qualified_names(shape), frozenset())
                narrow = rv.select_instruments(["patch"], qualified=shape)
                self.assertEqual(narrow.excluded, ())
                self.assertTrue(narrow.first_run)
                self.assertTrue(rv.first_run_for(shape))
        #: a QUALIFIED report still qualifies, so this is a reading and not a ban
        earned = {name: rv.QualificationRecord(
                      instrument=name,
                      contract_version=rv.contract_version_for(name),
                      qualified=True, reason="earned")
                  for name in rv.POLICY_EXCLUDABLE}
        self.assertEqual(rv.qualified_names(earned),
                         frozenset(rv.POLICY_EXCLUDABLE))
        self.assertEqual(set(rv.select_instruments(["patch"],
                                                   qualified=earned).excluded),
                         set(rv.POLICY_EXCLUDABLE))

    def test_the_report_maps_json_round_trip_reads_the_same(self):
        """The shape a lock snapshot or an artifact hands back: the same report
        after `as_dict()` and a JSON hop. It key-iterated identically, and a
        stored ledger answer is exactly what a later reader will be given."""
        report = self.all_unqualified_report()
        round_tripped = json.loads(json.dumps(
            {name: record.as_dict() for name, record in report.items()}))
        self.assertEqual(rv.qualified_names(round_tripped), frozenset())
        sel = rv.select_instruments(["patch"], qualified=round_tripped)
        self.assertEqual(sel.excluded, ())
        self.assertTrue(sel.first_run)
        #: and the qualified round trip is read as qualified — same rule, and
        #: still held to the CURRENT contract version
        earned = json.loads(json.dumps({
            name: rv.QualificationRecord(
                instrument=name, contract_version=rv.contract_version_for(name),
                qualified=True, reason="earned").as_dict()
            for name in rv.POLICY_EXCLUDABLE}))
        self.assertEqual(rv.qualified_names(earned),
                         frozenset(rv.POLICY_EXCLUDABLE))
        stale = json.loads(json.dumps({"cold-walk": rv.QualificationRecord(
            instrument="cold-walk", contract_version="cold-walk.0",
            qualified=True, reason="qualified under the previous contract"
        ).as_dict()}))
        self.assertEqual(rv.qualified_names(stale), frozenset())
        #: MUTATION CONTROL (round-4 review): `qualified is True` is the rule,
        #: not truthiness. A stringified boolean, a 1, a "yes" — every spelling
        #: a JSON hop or a hand edit can produce — reads as NOT qualified, in
        #: both the record and the dict shape.
        current = rv.contract_version_for("cold-walk")
        for spelling in ("false", "true", "True", "yes", 1, "1", [True]):
            with self.subTest(spelling=spelling):
                as_dict = {"cold-walk": {"qualified": spelling,
                                         "contract_version": current}}
                self.assertEqual(rv.qualified_names(as_dict), frozenset())
                as_record = {"cold-walk": rv.QualificationRecord(
                    instrument="cold-walk", contract_version=current,
                    qualified=spelling, reason="spelled, not decided")}
                self.assertEqual(rv.qualified_names(as_record), frozenset())

    def test_a_plain_list_of_names_still_selects(self):
        """The third legal shape, and the one every existing caller passes."""
        for shape in (list(rv.POLICY_EXCLUDABLE), tuple(rv.POLICY_EXCLUDABLE),
                      frozenset(rv.POLICY_EXCLUDABLE), set(rv.POLICY_EXCLUDABLE)):
            with self.subTest(shape=type(shape).__name__):
                self.assertEqual(rv.qualified_names(shape),
                                 frozenset(rv.POLICY_EXCLUDABLE))
                sel = rv.select_instruments(["patch"], qualified=shape)
                self.assertEqual(sel.selected, ("full-validator",))
                self.assertEqual(set(sel.excluded), set(rv.POLICY_EXCLUDABLE))
        self.assertEqual(rv.qualified_names(()), frozenset())
        self.assertEqual(rv.qualified_names(None), frozenset())
        self.assertEqual(rv.qualified_names(("  cold-walk  ",)),
                         frozenset({"cold-walk"}))

    def test_a_mapping_of_names_to_bare_truthy_values_is_refused(self):
        """MUTATION CONTROL. The shape that has to be refused rather than read,
        because reading it is the defect: `{name: True}` is indistinguishable
        from a key-iterated report, and the old reader accepted both.

        Refused at every door, not only at the normalizer — `qualified` reaches
        the module through four of them.
        """
        truthy = {name: True for name in rv.POLICY_EXCLUDABLE}
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.qualified_names(truthy)
        self.assertIn("never by iterating its keys", str(caught.exception))
        for call in (lambda: rv.select_instruments(["patch"], qualified=truthy),
                     lambda: rv.historical_selection(qualified=truthy),
                     lambda: rv.first_run_for(truthy),
                     lambda: rv.resolve_selection(
                         plan={"release_claims": ["patch"]}, qualified=truthy)):
            with self.assertRaises(rv.VerifyRefusal):
                call()
        #: and the neighbouring unreadable shapes, for the same reason
        for answer in ({"cold-walk": "yes"}, {"cold-walk": 1},
                       "cold-walk", ["cold-walk", 7]):
            with self.subTest(answer=answer):
                with self.assertRaises(rv.VerifyRefusal):
                    rv.qualified_names(answer)
        #: a mapping keyed by something that cannot be qualified is a shape
        #: error too — only the three excludable contracts can qualify (§1)
        with self.assertRaises(rv.VerifyRefusal):
            rv.qualified_names({"full-validator": rv.QualificationRecord(
                instrument="full-validator", contract_version="x",
                qualified=True, reason="")})

    # -- the historical branch obeys the same rules (§1) --------------------

    def test_the_historical_branch_carries_the_first_run_rule(self):
        """§1's first-run rule is about this run too: a historical plan does not
        re-tier, but it DOES select and run release-harness, whose contract is
        the new unqualified scenario.

        Before this the historical branch returned before the rule was ever
        reached: an explicit `first_run=True` was discarded without a word and
        the caller got fresh-context back.
        """
        upgraded = rv.resolve_selection(plan={"uid": "abcd1234"}, qualified=(),
                                        first_run=True)
        self.assertTrue(upgraded.historical)
        self.assertTrue(upgraded.first_run)
        self.assertEqual(upgraded.effective_return_mode, "calendar")
        self.assertEqual(set(upgraded.selected), ALL_FOUR)
        #: derived when the caller says nothing, exactly as the claimed branch
        derived = rv.resolve_selection(run={"uid": "f0159c8504a2"}, qualified=())
        self.assertTrue(derived.first_run)
        self.assertEqual(derived.effective_return_mode, "calendar")
        #: and once the contract IS qualified, the historical set is unchanged
        #: and the mode falls back to the declared default
        settled = rv.historical_selection(qualified=rv.POLICY_EXCLUDABLE)
        self.assertFalse(settled.first_run)
        self.assertEqual(settled.effective_return_mode, "fresh-context")
        self.assertEqual(set(settled.selected), ALL_FOUR)

    def test_the_historical_branch_refuses_the_same_silent_lowering(self):
        """MUTATION CONTROL. The guard §1 asks for, on the branch that did not
        have it: `first_run=False` against an unqualified contract was accepted
        here while being refused one branch over."""
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_selection(plan={"uid": "abcd1234"}, qualified=(),
                                 first_run=False)
        self.assertIn("lower verification", str(caught.exception))
        with self.assertRaises(rv.VerifyRefusal):
            rv.historical_selection(qualified=(), first_run=0)

    def test_the_historical_selection_marks_nothing_unqualified(self):
        """Pinned because it is a decision, not an oversight.

        `unqualified` names the instruments required ONLY because their
        contract has not qualified. On the historical branch every instrument
        is required by the historical contract itself, so the field stays empty
        — and a reader of §2's skip producer is not told that dropping one is a
        qualification question when there is nothing to drop.
        """
        sel = rv.historical_selection(qualified=())
        self.assertEqual(sel.unqualified, ())
        self.assertEqual(sel.excluded, ())
        self.assertEqual(set(sel.selected), ALL_FOUR)

    # -- one dispatcher (§1) -----------------------------------------------

    def test_resolve_selection_takes_exactly_one_context(self):
        """§1's "other consumers pass the locked plan/run context" — ONE of them.

        Both or neither is a caller that does not know which moment it is
        resolving, and the two are not interchangeable.
        """
        plan = {"release_claims": ["patch"]}
        with self.assertRaises(rv.VerifyRefusal):
            rv.resolve_selection(qualified=rv.POLICY_EXCLUDABLE)
        with self.assertRaises(rv.VerifyRefusal):
            rv.resolve_selection(plan=plan, run={"release_claims": ["patch"]},
                                 qualified=rv.POLICY_EXCLUDABLE)

    def test_resolve_selection_plan_branch_is_selection_for_plan(self):
        plan = {"release_claims": ["first-minute"],
                "rehearsal_return_mode": "calendar"}
        through_dispatcher = rv.resolve_selection(
            plan=plan, qualified=rv.POLICY_EXCLUDABLE)
        direct = rv.selection_for_plan(plan, qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(through_dispatcher.as_dict(), direct.as_dict())
        self.assertEqual(through_dispatcher.selected,
                         ("full-validator", "external-test"))

    def test_resolve_selection_run_branch_reads_the_locked_snapshot(self):
        """§6's planned candidate: "an existing locked run supplies claims"."""
        run = {rv.RUN_CLAIMS_KEY: ["machinery"],
               rv.RUN_RETURN_MODE_KEY: "fresh-context"}
        sel = rv.resolve_selection(run=run, qualified=rv.POLICY_EXCLUDABLE)
        self.assertFalse(sel.historical)
        self.assertEqual(sel.claims, ("machinery",))
        self.assertIn("release-harness", sel.selected)
        self.assertEqual(set(sel.excluded), {"external-test", "cold-walk"})

    def test_a_run_snapshot_without_claims_is_never_re_tiered(self):
        sel = rv.resolve_selection(run={"uid": "f0159c8504a2"})
        self.assertTrue(sel.historical)
        self.assertEqual(set(sel.selected), ALL_FOUR)

    def test_a_run_snapshot_recording_another_selection_refuses(self):
        """§1: a changed claim or policy after freeze cannot silently reuse the
        old evidence. The snapshot's stored answer is checked, not replayed.

        THE DANGEROUS DIRECTION ONLY: the live evaluation requires an instrument
        the snapshot never recorded, so the release's evidence is SHORT of what
        it now owes. The harmless direction — the snapshot is stricter — is
        pinned rather than refused, two tests down.
        """
        run = {rv.RUN_CLAIMS_KEY: ["patch"],
               rv.RUN_SELECTED_INSTRUMENTS_KEY: ["full-validator", "cold-walk"]}
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_selection(run=run, qualified=("cold-walk",))
        self.assertIn("invalidation", str(caught.exception))
        #: and it names what is newly required, not just that something moved
        self.assertIn("release-harness", str(caught.exception))

    def test_a_snapshot_stricter_than_the_live_policy_is_pinned_not_refused(self):
        """MUTATION CONTROL, and the wrongful refusal it removes — the exact
        sequence F1's own AC9 creates.

        A run is locked while nothing is qualified, so its snapshot records all
        four instruments. AC9 then qualifies the contracts for real. At freeze
        the live evaluation selects fewer — and the symmetric comparison that
        stood here refused the release outright, with the same force it refuses
        a policy that grew stronger. The release RAN MORE than the policy asks;
        its evidence is a strict superset; and the only recovery offered was a
        re-lock of a release whose evidence was already complete. §1 sends a
        changed CLAIM or POLICY down the invalidation path, and a ledger
        qualification is neither.
        """
        locked = rv.select_instruments(["patch"], qualified=())
        self.assertEqual(set(locked.selected), ALL_FOUR)
        run = {rv.RUN_CLAIMS_KEY: ["patch"],
               rv.RUN_RETURN_MODE_KEY: locked.declared_return_mode,
               rv.RUN_EFFECTIVE_RETURN_MODE_KEY: locked.effective_return_mode,
               rv.RUN_POLICY_VERSION_KEY: locked.policy_version,
               rv.RUN_SELECTED_INSTRUMENTS_KEY: list(locked.selected)}
        sel = rv.resolve_selection(run=run, qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(set(sel.selected), ALL_FOUR)
        self.assertEqual(sel.excluded, ())
        self.assertTrue(sel.snapshot_pinned)
        #: the locked calendar return is kept too — stronger evidence satisfies
        #: the weaker mode (§6), and dropping it would rewrite what the lock said
        self.assertEqual(sel.effective_return_mode, "calendar")
        #: and the reader is told, rather than left to infer it from a set
        text = "\n".join(rv.selection_summary_lines(sel))
        self.assertIn("Pinned by the locked run snapshot", text)
        self.assertIn("release-harness", sel.reasons)
        self.assertIn("locked run snapshot", sel.reasons["release-harness"])
        #: the pin is a bound axis: it cannot move between freeze and fire unseen
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged(
                rv.policy_binding(sel),
                rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE))
        self.assertIn("snapshot", str(caught.exception))

    def test_a_pinned_selection_can_still_disclose_what_it_does_exclude(self):
        """The pin must not become a ban on writing the rows the policy still
        authorizes: a snapshot that kept ONE extra instrument still excludes the
        others, and `policy_skip_row` re-derives against the live policy."""
        locked = rv.select_instruments(["patch"], qualified=("external-test",
                                                             "cold-walk"))
        run = {rv.RUN_CLAIMS_KEY: ["patch"],
               rv.RUN_EFFECTIVE_RETURN_MODE_KEY: locked.effective_return_mode,
               rv.RUN_SELECTED_INSTRUMENTS_KEY: list(locked.selected)}
        sel = rv.resolve_selection(run=run, qualified=rv.POLICY_EXCLUDABLE)
        self.assertTrue(sel.snapshot_pinned)
        self.assertIn("release-harness", sel.selected)
        self.assertEqual(set(sel.excluded), {"external-test", "cold-walk"})
        row = rv.policy_skip_row(
            "cold-walk", run_uid=RUN, candidate_sha256=DIGEST, selection=sel,
            qualified=rv.POLICY_EXCLUDABLE, policy_plan_ref="f015b7723685",
            evaluator="talos-t69", authorized_by="mike-maziarz",
            evidence_ref="run:f015b1e561d9/declaration-snapshot.json", at=STAMP)
        self.assertEqual(row["instrument"], "cold-walk")
        #: but the pin is a one-way relaxation: a selection claiming to be
        #: snapshot-pinned while excluding MORE than the live policy does is
        #: still a lie about a derivation, and the producer still refuses it.
        #: Every other axis agrees with the live evaluation here, so the refusal
        #: is the subset rule and nothing else.
        ledger = ("external-test", "cold-walk")
        overreaching = rv.ClaimSelection(
            claims=("patch",), selected=("full-validator",),
            excluded=("release-harness", "external-test", "cold-walk"),
            reasons=sel.reasons, declared_return_mode="fresh-context",
            effective_return_mode="calendar",
            policy_version=rv.CLAIM_POLICY_VERSION, historical=False,
            unqualified=("release-harness",), first_run=True,
            snapshot_pinned=True)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.policy_skip_row(
                "release-harness", run_uid=RUN, candidate_sha256=DIGEST,
                selection=overreaching, qualified=ledger,
                policy_plan_ref="f015b7723685", evaluator="talos-t69",
                authorized_by="mike-maziarz", evidence_ref="run:s", at=STAMP)
        self.assertIn("exclude less than the policy, never more",
                      str(caught.exception))

    def test_a_run_snapshot_from_another_policy_version_refuses(self):
        run = {rv.RUN_CLAIMS_KEY: ["patch"], rv.RUN_POLICY_VERSION_KEY: "f1.0"}
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_selection(run=run, qualified=rv.POLICY_EXCLUDABLE)
        self.assertIn("f1.0", str(caught.exception))

    def test_a_run_snapshot_with_a_weaker_effective_return_mode_refuses(self):
        run = {rv.RUN_CLAIMS_KEY: ["machinery"],
               rv.RUN_RETURN_MODE_KEY: "fresh-context",
               rv.RUN_EFFECTIVE_RETURN_MODE_KEY: "fresh-context"}
        #: Nothing is qualified, so the first-run rule upgrades to calendar and
        #: the snapshot's recorded fresh-context no longer describes this run.
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_selection(run=run, qualified=())
        self.assertIn("return mode", str(caught.exception))

    def test_an_agreeing_snapshot_resolves(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        run = {rv.RUN_CLAIMS_KEY: list(sel.claims),
               rv.RUN_RETURN_MODE_KEY: sel.declared_return_mode,
               rv.RUN_EFFECTIVE_RETURN_MODE_KEY: sel.effective_return_mode,
               rv.RUN_POLICY_VERSION_KEY: sel.policy_version,
               rv.RUN_SELECTED_INSTRUMENTS_KEY: list(sel.selected)}
        self.assertEqual(rv.resolve_selection(
            run=run, qualified=rv.POLICY_EXCLUDABLE).selected, sel.selected)

    def test_the_snapshot_keys_are_named_constants_the_writer_shares(self):
        #: One spelling, named once. NODE_INSTRUMENTS' comment in the module
        #: records what the alternative cost the last time.
        self.assertEqual(rv.RUN_SNAPSHOT_KEYS,
                         ("release_claims", "rehearsal_return_mode",
                          "effective_return_mode", "claim_policy_version",
                          "selected_instruments"))

    # -- the policy binding (§1) -------------------------------------------

    def test_policy_binding_is_the_stable_evaluated_form(self):
        sel = rv.select_instruments(["first-minute", "machinery"],
                                    qualified=rv.POLICY_EXCLUDABLE)
        bound = rv.policy_binding(sel)
        self.assertEqual(bound["release_claims"], ["first-minute", "machinery"])
        self.assertEqual(bound["claim_policy_version"], rv.CLAIM_POLICY_VERSION)
        self.assertEqual(bound["selected_instruments"], list(sel.selected))
        #: Prose is excluded on purpose: a wording fix must not read as a
        #: changed policy at the next freeze.
        self.assertNotIn("selection_reasons", bound)

    def test_assert_policy_unchanged_accepts_the_same_evaluation(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        rv.assert_policy_unchanged(rv.policy_binding(sel), sel)

    def test_a_claim_changed_after_freeze_is_named(self):
        frozen = rv.policy_binding(
            rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE))
        live = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged(frozen, live)
        self.assertIn("the declared claims", str(caught.exception))

    def test_a_changed_effective_return_mode_is_named(self):
        frozen = rv.policy_binding(
            rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE))
        live = rv.select_instruments(["machinery"],
                                     qualified=rv.POLICY_EXCLUDABLE,
                                     first_run=True)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged(frozen, live)
        self.assertIn("the effective return mode", str(caught.exception))

    def test_a_binding_that_cannot_say_what_was_frozen_refuses(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged({"release_claims": ["patch"]}, sel)
        self.assertIn("claim_policy_version", str(caught.exception))

    def test_a_qualification_reset_between_freeze_and_fire_is_named(self):
        """MUTATION CONTROL. §3: "A material scenario strengthening resets
        qualification for that version." §1: "A changed claim or policy after
        freeze cannot silently reuse the old evidence."

        The two selections below differ ONLY in whether the three-agent
        contract was qualified. Every other bound axis is byte-identical — the
        machinery claim selects release-harness either way, and a plan that
        already declared calendar cannot show the upgrade in its modes — so
        before `first_run` was bound, a package frozen while the contract was
        qualified could be fired after the reset and the binding reported no
        change at all.
        """
        frozen = rv.policy_binding(rv.select_instruments(
            ["machinery"], qualified=rv.POLICY_EXCLUDABLE, return_mode="calendar"))
        live = rv.select_instruments(["machinery"],
                                     qualified=("external-test", "cold-walk"),
                                     return_mode="calendar")
        #: the axes that did NOT move, so the test proves the new one is load-bearing
        for key in ("release_claims", "selected_instruments",
                    "policy_excluded_instruments", "declared_return_mode",
                    "effective_return_mode", "claim_policy_version"):
            self.assertEqual(frozen[key], rv.policy_binding(live)[key], key)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged(frozen, live)
        self.assertIn("the first-run rule's outcome", str(caught.exception))

    def test_a_contract_version_reset_between_freeze_and_fire_is_named(self):
        """MUTATION CONTROL. §3: "A material scenario strengthening resets
        qualification for that version." §1: "A changed claim or policy after
        freeze cannot silently reuse the old evidence."

        The binding recorded nine axes and not one of them was the instrument
        contract version whose qualification justified each exclusion — so
        freeze a patch release with every contract qualified, let the harness
        scenario strengthen to a new version, and the live binding was
        BYTE-IDENTICAL to the frozen one while the exclusion it authorized had
        lost its basis. The strengthening is simulated by moving the module's
        own map, which is exactly what a §3 strengthening does.
        """
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        frozen = rv.policy_binding(sel)
        self.assertEqual(frozen["instrument_contract_versions"]["release-harness"],
                         rv.SCENARIO_VERSION)
        strengthened = dict(rv.INSTRUMENT_CONTRACT_VERSIONS,
                            **{"release-harness": "f1-three-agent.2"})
        original = dict(rv.INSTRUMENT_CONTRACT_VERSIONS)
        rv.INSTRUMENT_CONTRACT_VERSIONS.update(strengthened)
        try:
            live = rv.select_instruments(["patch"],
                                         qualified=rv.POLICY_EXCLUDABLE)
            #: every OTHER bound axis is unmoved, so the new one is load-bearing
            for key in ("release_claims", "selected_instruments",
                        "policy_excluded_instruments", "declared_return_mode",
                        "effective_return_mode", "claim_policy_version",
                        "first_run", "unqualified_instruments"):
                self.assertEqual(frozen[key], rv.policy_binding(live)[key], key)
            with self.assertRaises(rv.VerifyRefusal) as caught:
                rv.assert_policy_unchanged(frozen, live)
            self.assertIn("instrument contract versions", str(caught.exception))
            self.assertIn("f1-three-agent.2", str(caught.exception))
        finally:
            rv.INSTRUMENT_CONTRACT_VERSIONS.clear()
            rv.INSTRUMENT_CONTRACT_VERSIONS.update(original)
        #: and the map is restored, so the rest of the suite reads the real one
        self.assertEqual(rv.contract_version_for("release-harness"),
                         rv.SCENARIO_VERSION)

    def test_the_binding_omits_prose_and_nothing_else(self):
        """Every non-prose axis of the evaluated form is bound.

        Read back from `as_dict` rather than asserted from the same tuple the
        module defines, so a field added to the evaluated form and forgotten
        here is a red rather than a silently unbound axis.
        """
        sel = rv.select_instruments(["patch"], qualified=("cold-walk",))
        unbound = set(sel.as_dict()) - set(rv.POLICY_BINDING_KEYS)
        self.assertEqual(unbound, {"selection_reasons"})
        self.assertEqual(rv.policy_binding(sel)["unqualified_instruments"],
                         ["release-harness", "external-test"])

    def test_an_unqualified_set_that_moved_after_freeze_is_named(self):
        frozen = rv.policy_binding(
            rv.select_instruments(["machinery"], qualified=("external-test",)))
        live = rv.select_instruments(["machinery"],
                                     qualified=("external-test", "cold-walk"))
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged(frozen, live)
        self.assertIn("required only for want of qualification",
                      str(caught.exception))

    def test_a_bumped_policy_version_is_named(self):
        """Mutation control: the frozen binding's version against a live one.

        The same comparison the module-constant mutation exercises, driven
        here through the production function rather than by editing the file.
        """
        frozen = rv.policy_binding(
            rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE))
        frozen["claim_policy_version"] = "f1.0"
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_policy_unchanged(frozen, rv.select_instruments(
                ["patch"], qualified=rv.POLICY_EXCLUDABLE))
        self.assertIn("the claim policy version", str(caught.exception))

    # -- what the graph and the legs owe each class (§6) --------------------

    def test_patch_and_first_minute_omit_the_release_legs(self):
        for claims in (["patch"], ["first-minute"]):
            sel = rv.select_instruments(claims, qualified=rv.POLICY_EXCLUDABLE)
            self.assertEqual(rv.required_legs(sel), (), claims)

    def test_machinery_and_historical_keep_both_release_legs(self):
        machinery = rv.select_instruments(["machinery"],
                                          qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(rv.required_legs(machinery), ("doc", "test"))
        self.assertEqual(rv.required_legs(rv.historical_selection()),
                         ("doc", "test"))

    def test_the_legs_mirror_cannot_drift_from_the_legs_module(self):
        #: release_verify names the legs so it can stay dependency-free; this
        #: is the guard that makes the mirror safe.
        self.assertEqual(rv.RELEASE_LEGS, release_legs.RELEASE_LEGS)

    def test_a_dependency_cannot_wait_on_an_omitted_receipt_node(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        applicable = set(rv.applicable_instrument_nodes(sel))
        omitted = set(rv.omitted_instrument_nodes(sel))
        self.assertEqual(applicable & omitted, set())
        self.assertEqual(applicable | omitted, set(rv.INSTRUMENT_NODES.values()))
        self.assertEqual(applicable, {rv.INSTRUMENT_NODES["full-validator"]})
        #: The omitted set is the excluded instruments' nodes, read back
        #: through the graph rather than asserted from the same list.
        self.assertEqual(
            omitted, {rv.INSTRUMENT_NODES[n] for n in sel.excluded})

    def test_every_node_resolves_back_to_its_instrument(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(
            [rv.instrument_for_node(node)
             for node in rv.applicable_instrument_nodes(sel)],
            list(sel.selected))

    # -- the wording homes (§1, §4) ----------------------------------------

    def test_the_ship_gates_summary_names_claims_exclusions_and_the_upgrade(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE,
                                    first_run=True)
        text = "\n".join(rv.selection_summary_lines(sel))
        self.assertIn("machinery", text)
        self.assertIn("external-test", text)
        self.assertIn("first-run rule", text)
        self.assertIn("calendar", text)

    def test_a_historical_summary_says_it_was_not_re_tiered(self):
        text = "\n".join(rv.selection_summary_lines(rv.historical_selection()))
        self.assertIn("historical", text)
        for name in rv.INSTRUMENTS:
            self.assertIn(name, text)

    def test_the_requirements_view_shows_what_was_dropped(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        lines = rv.requirement_lines(sel)
        rendered = "\n".join(lines)
        for name in rv.INSTRUMENTS:
            self.assertIn(name, rendered)
        self.assertIn("NOT APPLICABLE", rendered)
        self.assertIn("release legs", rendered)

    # -- AC1's counterexample: no size inference ---------------------------

    def test_nothing_in_the_selection_path_consults_diff_size_or_file_count(self):
        """§1: "Claim classification is the release owner's judgment, not a
        file-count or diff-size inference." The test-spec's AC1 counterexample
        is "lower-tier inference from line count".

        Two ways, because either alone is weak: the same claims with wildly
        different size metadata must select identically, AND no function on the
        selection path may so much as mention a size.
        """
        small = {"release_claims": ["machinery"], "changed_files": 1,
                 "diff_lines": 2, "lines_changed": 2}
        huge = {"release_claims": ["machinery"], "changed_files": 4211,
                "diff_lines": 180345, "lines_changed": 180345}
        self.assertEqual(
            rv.resolve_selection(plan=small, qualified=rv.POLICY_EXCLUDABLE).as_dict(),
            rv.resolve_selection(plan=huge, qualified=rv.POLICY_EXCLUDABLE).as_dict())
        #: And a one-line patch that CLAIMS machinery still gets the harness:
        #: the claim decides, not the size.
        self.assertIn("release-harness",
                      rv.resolve_selection(plan=small,
                                           qualified=rv.POLICY_EXCLUDABLE).selected)

        forbidden = ("diff_lines", "changed_files", "lines_changed", "file_count",
                     "diff_size", "loc_changed")
        for func in (rv.resolve_selection, rv.selection_for_plan,
                     rv.selection_for_run, rv.select_instruments,
                     rv.normalize_claims, rv.historical_selection,
                     rv.required_legs, rv.first_run_for):
            source = inspect.getsource(func)
            for token in forbidden:
                self.assertNotIn(token, source,
                                 f"{func.__name__} consults {token}")


class FirstRunQualification(unittest.TestCase):
    """AC3 — an unqualified instrument contract cannot be silently excluded;
    a real successful run qualifies only that contract."""

    def test_unqualified_instrument_stays_required_even_for_patch(self):
        #: The interlock F1 exists to create. The stronger three-agent
        #: scenario is a NEW contract version and unqualified at design time,
        #: so it is required by every class — including the lightest one —
        #: until it has passed once for real.
        sel = rv.select_instruments(["patch"], qualified=())
        self.assertIn("release-harness", sel.selected)
        self.assertEqual(sel.excluded, ())

    def test_the_reason_says_unqualified_not_selected(self):
        sel = rv.select_instruments(["patch"], qualified=())
        self.assertIn("qualification", sel.reasons["release-harness"].lower())

    def test_qualifying_one_contract_does_not_qualify_the_others(self):
        sel = rv.select_instruments(["patch"], qualified=("cold-walk",))
        self.assertEqual(sel.excluded, ("cold-walk",))
        self.assertIn("release-harness", sel.selected)
        self.assertIn("external-test", sel.selected)

    def test_a_claim_selected_instrument_is_required_regardless_of_qualification(self):
        #: Qualification governs EXCLUSION only. An instrument the claim
        #: selects runs whether or not it has ever been excluded before.
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertIn("release-harness", sel.selected)
        self.assertNotIn("release-harness", sel.excluded)

    def test_nothing_is_excluded_when_nothing_is_qualified(self):
        for claims in (["patch"], ["first-minute"], ["machinery"],
                       ["first-minute", "machinery"]):
            sel = rv.select_instruments(claims, qualified=())
            self.assertEqual(sel.excluded, (), claims)
            self.assertEqual(set(sel.selected), ALL_FOUR, claims)

    # -- the ledger, against the releases this Studio actually ran ----------

    def setUp(self):
        self._studios = []

    def tearDown(self):
        for studio in self._studios:
            studio.destroy()

    def studio(self, run_dir=None, uids=(HARNESS_EVIDENCE_UID,
                                          COLD_WALK_EVIDENCE_UID,
                                          EXTERNAL_TEST_EVIDENCE_UID)):
        studio = CopiedEvidence(run_dir or V195_RUN_DIR, uids=uids)
        self._studios.append(studio)
        return studio

    def qualified(self, studio, **over):
        return rv.qualified_instruments(studio.events(),
                                        evidence_resolvers=studio.resolvers(**over))

    def report(self, studio, **over):
        return rv.qualification_report(studio.events(),
                                       evidence_resolvers=studio.resolvers(**over))

    def test_the_v195_journal_qualifies_the_two_unchanged_contracts(self):
        """§3: "Reuse historical evidence for unchanged instrument contracts."

        Read from the real v1.95 journal and the real records it points at:
        the founder's external test and the three-persona cold walk both ran,
        resolved and were independently signed off, so their contracts are
        qualified and a release that claims neither may exclude them.
        """
        studio = self.studio()
        self.assertEqual(self.qualified(studio), frozenset({"external-test",
                                                            "cold-walk"}))

    def test_the_new_scenario_is_unqualified_by_the_walk_that_proved_the_old_one(self):
        """§3: "The stronger F1 scenario is a new contract version and is
        UNQUALIFIED at design time." The v1.95 agent walk is real, passing,
        resolvable and independently verified — and it attests the SUPERSEDED
        contract, which is the whole point of versioning qualification."""
        record = self.report(self.studio())["release-harness"]
        self.assertFalse(record.qualified)
        self.assertEqual(record.contract_version, rv.SCENARIO_VERSION)
        self.assertIn(rv.SUPERSEDED_CONTRACT_VERSIONS["release-harness"],
                      record.reason)

    def test_a_patch_release_still_has_to_run_the_harness_on_real_evidence(self):
        """The interlock, end to end, with nothing hand-fed: real journal ->
        ledger -> selector. §3: "every candidate selection keeps that scenario
        required, including patch"."""
        sel = rv.select_instruments(["patch"], qualified=self.qualified(self.studio()))
        self.assertIn("release-harness", sel.selected)
        self.assertEqual(set(sel.excluded), {"external-test", "cold-walk"})
        self.assertEqual(sel.unqualified, ("release-harness",))
        self.assertTrue(sel.first_run)
        self.assertEqual(sel.effective_return_mode, "calendar")

    def test_a_signed_human_skip_does_not_qualify_the_instrument(self):
        """MUTATION CONTROL. v1.96 skipped the harness with Mike's signed
        authorization (run.jsonl rows 75-78, 93). §3: "the existing explicit
        human excusal remains possible but does not qualify it"."""
        studio = self.studio(V196_RUN_DIR, uids=())
        report = self.report(studio)
        self.assertFalse(report["release-harness"].qualified)
        self.assertIn("skipped", report["release-harness"].reason)
        self.assertNotIn("release-harness", self.qualified(studio))
        #: and a patch selection therefore still requires it
        self.assertIn("release-harness",
                      rv.select_instruments(["patch"],
                                            qualified=self.qualified(studio)).selected)

    def test_the_v196_journal_qualifies_both_founder_instruments_through_the_declared_record(self):
        """§3: "Reuse historical evidence for unchanged instrument contracts",
        measured from BOTH completed releases, not one (round-4 review).

        v1.96's founder-test note f015cdc5b43e is the one record in this tree
        that DECLARES its instruments — `evidence_for_instruments:
        [external-test, cold-walk]` — because the founder's own three cold
        rounds were the walk, and both v1.96 receipts cite that one note. It
        measures as external-test (`tested_by`) and declares both, so the
        declaration extends the measurement and the ledger qualifies both
        unchanged contracts on it: human-mode PASS, executed by mike, each
        independently verified by an accepted step gate on its own node. The
        harness stays unqualified on its signed skip, as the previous test
        pins. Driven through the real journal, the real resolvers and the real
        record; the only copy is the temp studio's.
        """
        studio = self.studio(V196_RUN_DIR, uids=("f015cdc5b43e",))
        report = self.report(studio)
        self.assertEqual(rv.evidence_instruments(studio.record("f015cdc5b43e")),
                         ("external-test", "cold-walk"))
        for name in ("external-test", "cold-walk"):
            with self.subTest(instrument=name):
                self.assertTrue(report[name].qualified, report[name].reason)
                self.assertIn("f015cdc5b43e", report[name].reason)
                self.assertIn("executed by mike", report[name].reason)
                self.assertIn("independently verified", report[name].reason)
        self.assertFalse(report["release-harness"].qualified)
        self.assertEqual(self.qualified(studio),
                         frozenset({"external-test", "cold-walk"}))
        #: and without the declaring note copied in, cold-walk drops out — its
        #: receipt cites a record the ledger cannot read, which is a refusal,
        #: never a fallback to the receipt's own word. external-test still
        #: qualifies, on the run folder's own external-test-result.md (the
        #: artifact bc6b17ec's exit criterion names), which the fixture copies.
        bare = self.studio(V196_RUN_DIR, uids=())
        self.assertEqual(self.qualified(bare), frozenset({"external-test"}))
        self.assertIn("f015cdc5b43e", self.report(bare)["cold-walk"].reason)

    def test_a_later_failed_verification_supersedes_the_earlier_signoff(self):
        """MUTATION CONTROL. Argus A179's spot check (f015477b850b, item 1):
        `_journal_verification` filtered out every non-passing row BEFORE
        choosing the winner, so a `verification_receipt` that later FAILED the
        same cold-walk evidence on the same node and run left the older
        passing signoff standing, and the contract qualified on retracted
        verification. Reproduced on a copy of v1.95's real journal.

        The rule now: the latest in-scope verification decides, whatever it
        says. Other evidence and other runs never reach the decision.
        """
        studio = self.studio()
        rows = studio.events()
        node = rv.INSTRUMENT_NODES["cold-walk"]
        signoffs = [r for r in rows
                    if r.get("step") == node and r.get("event") == "human_signoff"]
        self.assertTrue(signoffs, "the v1.95 journal carries a cold-walk signoff")
        self.assertTrue(self.report(studio)["cold-walk"].qualified)

        def verification(evidence_ref, verdict, ts, trace=None):
            row = json.loads(json.dumps(signoffs[-1]))
            row["event"] = "verification_receipt"
            row["ts"] = ts
            row["span_id"] = f"t69-{verdict}-{ts[11:13]}"
            if trace:
                row["trace_id"] = trace
            row["data"].update(verdict=verdict, evidence_ref=evidence_ref)
            return row

        later_fail = verification(COLD_WALK_EVIDENCE_UID, "fail",
                                  "2026-09-08T19:00:00Z")
        superseded = rv.qualification_report(rows + [later_fail],
                                             evidence_resolvers=studio.resolvers())
        self.assertFalse(superseded["cold-walk"].qualified,
                         superseded["cold-walk"].reason)
        #: unrelated evidence: a failed verification of the EXTERNAL TEST's
        #: record says nothing about the cold walk
        unrelated = verification(EXTERNAL_TEST_EVIDENCE_UID, "fail",
                                 "2026-09-08T19:00:00Z")
        self.assertTrue(rv.qualification_report(
            rows + [unrelated], evidence_resolvers=studio.resolvers()
        )["cold-walk"].qualified)
        #: another run: a row on this node that this journal does not bind to
        #: this run never reaches the decision
        foreign = verification(COLD_WALK_EVIDENCE_UID, "fail",
                               "2026-09-08T19:00:00Z", trace="not-this-run")
        self.assertTrue(rv.qualification_report(
            rows + [foreign], evidence_resolvers=studio.resolvers()
        )["cold-walk"].qualified)
        #: and a later PASS after the failure stands again — the latest
        #: decides, in both directions
        later_pass = verification(COLD_WALK_EVIDENCE_UID, "pass",
                                  "2026-09-08T20:00:00Z")
        restored = rv.qualification_report(rows + [later_fail, later_pass],
                                           evidence_resolvers=studio.resolvers())
        self.assertTrue(restored["cold-walk"].qualified, restored["cold-walk"].reason)

    def scenario_versioned_studio(self, **over):
        """A throwaway studio in which the harness evidence declares the CURRENT
        scenario version AND the real-calendar return that version requires.

        This is the ledger's yes-branch rehearsal and nothing else: it proves
        the ledger can say yes, so its no is a judgement rather than a
        constant. It writes only inside a temp directory — the real record
        f015fe026fe7 attests the v1.95 contract and is not touched, and §3's
        "not a fabricated claim of F1 execution" is about the vault, which no
        test here can reach.

        The return fields are part of the yes, not decoration: §5 requires "one
        independent real-calendar return … to qualify the new day-two contract
        initially", so evidence that does not record one is not what qualifies
        this contract. `over` lets a test weaken exactly one of them and watch
        the yes turn into a no.
        """
        fields = {"scenario_version": rv.SCENARIO_VERSION,
                  "return_coverage": rv.RETURN_COVERAGE_CALENDAR,
                  "requested_return_date": "2026-09-06",
                  "actual_return_date": "2026-09-07"}
        fields.update(over)
        studio = self.studio(uids=(HARNESS_EVIDENCE_UID,))
        for key, value in fields.items():
            if value is None:
                continue
            studio.add_frontmatter(HARNESS_EVIDENCE_UID, f'{key}: "{value}"')
        studio.stamp_receipt("release-harness",
                             scenario_version=rv.SCENARIO_VERSION)
        return studio

    def test_a_scenario_versioned_record_is_what_would_qualify_the_new_contract(self):
        studio = self.scenario_versioned_studio()
        record = self.report(studio)["release-harness"]
        self.assertTrue(record.qualified, record.reason)
        self.assertEqual(record.evidence_uid, HARNESS_EVIDENCE_UID)
        self.assertEqual(record.verified_by, "metis-g123")
        self.assertFalse(rv.first_run_for(self.qualified(studio)))

    def test_deleting_the_governed_record_drops_the_instrument(self):
        """MUTATION CONTROL. The receipt row stays; only the record it cites
        goes. §3: "Code must check the evidence it cites"."""
        studio = self.scenario_versioned_studio()
        self.assertIn("release-harness", self.qualified(studio))
        studio.delete(HARNESS_EVIDENCE_UID)
        self.assertNotIn("release-harness", self.qualified(studio))
        self.assertIn("did not resolve", self.report(studio)["release-harness"].reason)

    def test_deleting_a_historical_record_drops_its_qualified_instrument(self):
        """The same control on evidence that qualifies for real: the cold walk."""
        studio = self.studio()
        self.assertIn("cold-walk", self.qualified(studio))
        studio.delete(COLD_WALK_EVIDENCE_UID)
        self.assertNotIn("cold-walk", self.qualified(studio))
        self.assertIn("resolved to nothing",
                      self.report(studio)["cold-walk"].reason)

    def test_one_changed_hex_digit_in_the_evidence_digest_refuses(self):
        """MUTATION CONTROL. The record's package_sha256, one digit different
        from the bytes the receipt names."""
        studio = self.scenario_versioned_studio()
        self.assertIn("release-harness", self.qualified(studio))
        studio.rewrite(HARNESS_EVIDENCE_UID,
                       f"package_sha256: {V195_CANDIDATE}",
                       f"package_sha256: b{V195_CANDIDATE[1:]}")
        self.assertNotIn("release-harness", self.qualified(studio))

    def test_the_ledger_checks_the_digest_even_when_the_resolver_does_not(self):
        """The ledger verifies the binding itself rather than trusting the
        resolver's word — a permissive resolver cannot qualify bad evidence."""
        studio = self.scenario_versioned_studio()
        studio.rewrite(HARNESS_EVIDENCE_UID,
                       f"package_sha256: {V195_CANDIDATE}",
                       f"package_sha256: b{V195_CANDIDATE[1:]}")
        permissive = lambda receipt: studio.record(HARNESS_EVIDENCE_UID)  # noqa: E731
        report = rv.qualification_report(
            studio.events(), evidence_resolvers={"release-harness": permissive})
        self.assertFalse(report["release-harness"].qualified)
        self.assertIn("not this execution", report["release-harness"].reason)

    # -- the other three bindings the ledger owes itself (§3) --------------
    #
    # The digest leg above had a permissive-resolver twin; the run, executor and
    # agent-identity legs had none, and all three could be deleted with the
    # whole suite still green. They are the interlock §3 exists for — "Code must
    # check the evidence it cites" — and for external-test in particular they
    # are the ONLY binding there is: `CopiedEvidence.external_test_resolver`
    # ignores the receipt entirely and returns the run folder's
    # external-test-result.md whenever the file exists.

    def test_evidence_naming_another_run_does_not_qualify(self):
        """MUTATION CONTROL. The record's own run uid, pointed at the OTHER
        release this Studio ran. §2: "Evidence from another release does not
        transfer"."""
        studio = self.studio()
        self.assertIn("cold-walk", self.qualified(studio))
        studio.rewrite(COLD_WALK_EVIDENCE_UID,
                       f"release_pipeline_run_uid: {V195_RUN_UID}",
                       "release_pipeline_run_uid: f0159c8504a2")
        self.assertNotIn("cold-walk", self.qualified(studio))
        reason = self.report(studio)["cold-walk"].reason
        self.assertIn("f0159c8504a2", reason)
        self.assertIn(V195_RUN_UID, reason)

    def test_the_ledger_checks_the_run_uid_even_when_the_resolver_does_not(self):
        """The run axis' twin of the digest test above: it is the LEDGER's
        check being proved, not the resolver's."""
        studio = self.scenario_versioned_studio()
        studio.rewrite(HARNESS_EVIDENCE_UID,
                       f'release_pipeline_run_uid: "{V195_RUN_UID}"',
                       'release_pipeline_run_uid: "f0159c8504a2"')
        permissive = lambda receipt: studio.record(HARNESS_EVIDENCE_UID)  # noqa: E731
        report = rv.qualification_report(
            studio.events(), evidence_resolvers={"release-harness": permissive})
        self.assertFalse(report["release-harness"].qualified)
        self.assertIn("names run f0159c8504a2", report["release-harness"].reason)

    def test_the_ledger_checks_the_executor_class_even_when_the_resolver_does_not(self):
        """MUTATION CONTROL. §5: "Only the existing receipt writer may summarize
        them as release-harness agent-mode PASS after the checker validates
        every required stage."

        `test_the_harness_resolver_cannot_qualify_the_other_two` proves the
        PRODUCTION resolver's ownership check (tropo-check-harness-receipt.py
        :185-191). This proves the ledger's own duplicate of it, which is what
        the module's header claims when it says a lax resolver "cannot
        manufacture a qualification here".
        """
        studio = self.scenario_versioned_studio()
        studio.rewrite(HARNESS_EVIDENCE_UID,
                       "executed_by: sa.release-test-harness",
                       "executed_by: vela-v74")
        permissive = lambda receipt: studio.record(HARNESS_EVIDENCE_UID)  # noqa: E731
        report = rv.qualification_report(
            studio.events(), evidence_resolvers={"release-harness": permissive})
        self.assertFalse(report["release-harness"].qualified)
        self.assertIn("'vela-v74'", report["release-harness"].reason)
        self.assertIn("sa.release-test-harness", report["release-harness"].reason)

    def test_an_agent_authored_external_test_does_not_qualify(self):
        """MUTATION CONTROL. §1: "A first-minute claim is never fulfilled by an
        automated agent claiming to be Mike."

        The rule had no test at all: the external-test resolver only ever
        returned the founder's real result file, so the ledger was never handed
        an agent-authored external-test record. Here the copied artifact names
        a session agent as the tester, and nothing else changes.
        """
        studio = self.studio()
        self.assertIn("external-test", self.qualified(studio))
        studio.rewrite_artifact("external-test-result.md",
                                "tested_by: mike", "tested_by: sa.cold-boot")
        self.assertNotIn("external-test", self.qualified(studio))
        reason = self.report(studio)["external-test"].reason
        self.assertIn("agent identity", reason)
        self.assertIn("sa.cold-boot", reason)

    # -- the evidence's own result (§3) ------------------------------------

    def test_evidence_recording_a_failing_verdict_does_not_qualify(self):
        """MUTATION CONTROL. §2: "choosing a lighter class must not erase a
        known failure." The only failure-shaped controls were on the RECEIPT's
        verdict; this one is on the evidence record's own."""
        studio = self.studio()
        self.assertIn("cold-walk", self.qualified(studio))
        studio.rewrite(COLD_WALK_EVIDENCE_UID, "verdict: pass", "verdict: fail")
        self.assertNotIn("cold-walk", self.qualified(studio))
        self.assertIn("cannot qualify an exclusion",
                      self.report(studio)["cold-walk"].reason)

    def test_a_failure_spelled_in_any_other_result_field_does_not_qualify(self):
        """§5's aggregate schema has a "final verdict" field whose exact
        spelling is not yet fixed, and the ledger read `verdict` or `outcome`
        and nothing else — so evidence that passed in one field and failed in
        another qualified the contract."""
        for field, value in (("final_verdict", "FAILED"),
                             ("result", "fail"),
                             ("scenario_result", "timeout")):
            with self.subTest(field=field):
                studio = self.studio()
                studio.add_frontmatter(COLD_WALK_EVIDENCE_UID,
                                       f'{field}: "{value}"')
                self.assertNotIn("cold-walk", self.qualified(studio))
                self.assertIn(field, self.report(studio)["cold-walk"].reason)

    def test_evidence_that_records_no_result_at_all_does_not_qualify(self):
        """Absence is not agreement, the same rule the run and digest checks
        already applied. An unreadable verdict was read as no objection."""
        studio = self.studio()
        studio.rewrite(COLD_WALK_EVIDENCE_UID, "verdict: pass",
                       "walk_disposition: pass")
        self.assertNotIn("cold-walk", self.qualified(studio))
        self.assertIn("absence is not agreement",
                      self.report(studio)["cold-walk"].reason)

    # -- the return the evidence actually performed (§5, §6) ---------------

    def test_a_fresh_context_return_cannot_qualify_the_calendar_contract(self):
        """MUTATION CONTROL. §5: "One independent real-calendar return is
        required to qualify the new day-two contract initially." §6: "A
        fresh-context PASS cannot fulfill calendar mode."

        This is the loop the ledger could not see: qualifying release-harness
        also switches the first-run rule off, so a walk that explicitly did not
        do a calendar return both retired the instrument from every later patch
        release AND removed the upgrade that would have demanded the return.
        """
        studio = self.scenario_versioned_studio(
            return_coverage=rv.RETURN_COVERAGE_FRESH_CONTEXT)
        report = self.report(studio)["release-harness"]
        self.assertFalse(report.qualified)
        self.assertIn(rv.RETURN_COVERAGE_CALENDAR, report.reason)
        #: and the patch release therefore still runs it, with calendar required
        sel = rv.select_instruments(["patch"], qualified=self.qualified(studio))
        self.assertIn("release-harness", sel.selected)
        self.assertEqual(sel.effective_return_mode, "calendar")

    def test_calendar_evidence_that_names_no_dates_does_not_qualify(self):
        """§6: "Calendar evidence must additionally show the real return date at
        or after the checkpoint date"."""
        for dropped in ("requested_return_date", "actual_return_date"):
            with self.subTest(dropped=dropped):
                studio = self.scenario_versioned_studio(**{dropped: None})
                report = self.report(studio)["release-harness"]
                self.assertFalse(report.qualified)
                self.assertIn("date", report.reason)

    def test_a_return_before_its_own_checkpoint_does_not_qualify(self):
        """§6: "an incomplete future-date checkpoint cannot fulfill either
        completed return claim"."""
        studio = self.scenario_versioned_studio(
            requested_return_date="2026-09-20", actual_return_date="2026-09-07")
        report = self.report(studio)["release-harness"]
        self.assertFalse(report.qualified)
        self.assertIn("before its checkpoint date", report.reason)

    def test_the_coverage_label_reads_either_vocabulary_as_one_fact(self):
        #: §5 fixes the coverage wording; the run snapshot and the scenario
        #: report may spell the same fact as a MODE. One mapping, not two rules.
        self.assertEqual(rv.evidence_return_coverage({"return_mode": "calendar"}),
                         rv.RETURN_COVERAGE_CALENDAR)
        self.assertEqual(
            rv.evidence_return_coverage(
                {"return_coverage": rv.RETURN_COVERAGE_FRESH_CONTEXT}),
            rv.RETURN_COVERAGE_FRESH_CONTEXT)
        self.assertEqual(rv.evidence_return_coverage({}), "")
        #: §5 names the weaker label outright and forbids the other spelling
        self.assertEqual(rv.RETURN_COVERAGE_FRESH_CONTEXT, "fresh-context-return")
        self.assertNotIn("calendar-day-two", rv.RETURN_MODE_COVERAGE.values())

    # -- what the third leg actually is, and when (§3) ----------------------

    def test_a_verification_predating_the_evidence_does_not_qualify(self):
        """MUTATION CONTROL. §3's third leg carried no time at all, so a signoff
        dated 2020-01-01 qualified an execution dated 2026.

        Anchored to the EVIDENCE, not to the receipt: the runtime writes the
        human_signoff FIRST and the receipt as its consequence (v1.95 rows
        94/99 are three seconds apart in that order), so a rule demanding the
        verification post-date the receipt would refuse every real human-gated
        instrument this Studio has run — which the next test pins.
        """
        studio = self.studio()
        stale = {"verdict": "accepted", "signed_by": "mike-maziarz",
                 "ref": COLD_WALK_EVIDENCE_UID, "ts": "2020-01-01T00:00:00Z"}
        report = rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification={"cold-walk": stale})
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("before the evidence it verifies",
                      report["cold-walk"].reason)
        #: an undated one cannot be placed at all
        undated = {k: v for k, v in stale.items() if k != "ts"}
        self.assertFalse(rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification={"cold-walk": undated})["cold-walk"].qualified)

    def test_the_real_signoffs_precede_their_receipts_by_seconds(self):
        """The measurement the rule above is anchored on, read from the journal
        rather than asserted: for a human-gated instrument the signoff is the
        CAUSE of the receipt, so it is always earlier."""
        studio = self.studio()
        rows = studio.events()
        for instrument, node in (("external-test", "bc6b17ec"),
                                 ("cold-walk", "c6b61fb9")):
            signoffs = [r for r in rows if r.get("event") == "human_signoff"
                        and r.get("step") == node]
            passing = [r for r in rows
                       if (r.get("data") or {}).get("instrument") == instrument
                       and (r.get("data") or {}).get("verdict") == "pass"]
            self.assertTrue(signoffs and passing, instrument)
            self.assertLess(signoffs[-1]["ts"],
                            passing[-1]["data"]["started_at"], instrument)

    def test_the_reason_says_when_the_third_leg_was_only_a_step_gate(self):
        """§3 asks for independent verification; the runtime's human_signoff row
        carries {verdict, step, signed_by, signer_principal_uid} and names
        neither the evidence record nor the instrument's verdict. It is still
        accepted — it is the only independent human attestation the runtime
        emits — but a reader must not be told 'independently verified' about a
        step gate without being told which shape it was."""
        studio = self.studio()
        step_gate = self.report(studio)["cold-walk"]
        self.assertTrue(step_gate.qualified)
        self.assertIn("step gate", step_gate.reason)
        self.assertIn(rv.INSTRUMENT_NODES["cold-walk"], step_gate.reason)
        #: the stronger shape names the evidence, and says so instead
        harness = self.report(self.scenario_versioned_studio())["release-harness"]
        self.assertTrue(harness.qualified, harness.reason)
        self.assertIn(f"naming evidence {HARNESS_EVIDENCE_UID}", harness.reason)
        self.assertNotIn("step gate", harness.reason)

    def test_each_instrument_qualifies_through_its_own_resolver(self):
        """MUTATION CONTROL. Three separate ledger runs, one resolver each."""
        studio = self.studio()
        self.assertEqual(
            rv.qualified_instruments(
                studio.events(),
                evidence_resolvers={"external-test": studio.external_test_resolver}),
            frozenset({"external-test"}))
        self.assertEqual(
            rv.qualified_instruments(
                studio.events(),
                evidence_resolvers={"cold-walk": studio.cold_walk_resolver}),
            frozenset({"cold-walk"}))
        self.assertEqual(
            rv.qualified_instruments(
                studio.events(),
                evidence_resolvers={"release-harness": studio.harness_resolver}),
            frozenset())

    def test_the_harness_resolver_cannot_qualify_the_other_two(self):
        """MUTATION CONTROL. tropo-check-harness-receipt.py:185-191 requires
        sa.release-test-harness to own the evidence; the founder's external
        test and the cold walk are owned by a human, so pointing the harness
        resolver at them resolves nothing."""
        studio = self.studio()
        report = rv.qualification_report(
            studio.events(),
            evidence_resolvers={"external-test": studio.harness_resolver,
                                "cold-walk": studio.harness_resolver})
        self.assertFalse(report["external-test"].qualified)
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("not sa.release-test-harness",
                      report["external-test"].reason)

    def test_a_pass_word_with_nothing_behind_it_does_not_qualify(self):
        """§3: "a PASS word by itself … does not qualify"."""
        studio = self.studio()
        report = rv.qualification_report(
            studio.events(),
            evidence_resolvers={name: (lambda receipt: None)
                                for name in rv.POLICY_EXCLUDABLE})
        self.assertEqual([r.qualified for r in report.values()],
                         [False, False, False])
        self.assertIn("claim, not evidence", report["cold-walk"].reason)

    def test_a_local_fake_rehearsal_does_not_qualify(self):
        """§3 again, and §5: "Fake adapters … can never emit qualifying
        agent-mode evidence"."""
        studio = self.scenario_versioned_studio()
        studio.rewrite(HARNESS_EVIDENCE_UID,
                       'harness_mode: "agent-executed package-bound"',
                       'harness_mode: "local-fake rehearsal"')
        self.assertNotIn("release-harness", self.qualified(studio))
        self.assertIn("local-fake", self.report(studio)["release-harness"].reason)

    def test_evidence_nobody_independently_verified_does_not_qualify(self):
        """§3's third leg. Two of three is not qualification."""
        studio = self.studio()
        report = rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification=lambda instrument, receipt, evidence: None)
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("independent verification", report["cold-walk"].reason)

    def test_evidence_verified_by_its_own_producer_does_not_qualify(self):
        studio = self.studio()
        producer = {"verdict": "pass", "signed_by": "metis-g123",
                    "ref": COLD_WALK_EVIDENCE_UID}
        report = rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification={"cold-walk": producer})
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("who produced it", report["cold-walk"].reason)

    def test_a_verification_naming_other_evidence_does_not_qualify(self):
        studio = self.studio()
        report = rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification={"cold-walk": {
                "verdict": "pass", "signed_by": "mike-maziarz",
                "ref": "deadbeef"}})
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("names evidence", report["cold-walk"].reason)

    def test_future_dated_evidence_does_not_qualify(self):
        studio = self.studio()
        report = rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            now="2026-09-01T00:00:00Z")
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("has not happened yet", report["cold-walk"].reason)

    def test_an_empty_journal_qualifies_nothing(self):
        studio = self.studio()
        self.assertEqual(
            rv.qualified_instruments([], evidence_resolvers=studio.resolvers()),
            frozenset())

    def test_a_resolver_for_an_instrument_that_cannot_be_excluded_refuses(self):
        studio = self.studio()
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.qualified_instruments(
                studio.events(),
                evidence_resolvers={"full-validator": studio.harness_resolver})
        self.assertIn("full-validator", str(caught.exception))

    def test_an_instrument_with_no_resolver_stays_unqualified(self):
        studio = self.studio()
        self.assertEqual(
            rv.qualified_instruments(studio.events(), evidence_resolvers={}),
            frozenset())

    # -- §2's receipt precedence, applied by the ledger too ------------------

    def test_a_later_failure_retracts_the_pass_that_would_have_qualified(self):
        """MUTATION CONTROL. §2: "choosing a lighter class must not erase a
        known failure"; §3: "a real successful run qualifies only that
        contract".

        The ledger walked the journal in file order and qualified on the FIRST
        row that passed, so a cold walk that PASSED at 01:46 and FAILED at 09:30
        on the same run qualified its contract — and `resolve_receipt_set`, the
        reader that owns precedence, refused the identical history one function
        away. Qualification is what switches an instrument off for every later
        release, so reading a superseded pass here has a longer fuse than
        reading one at the gate.
        """
        studio = self.studio()
        self.assertIn("cold-walk", self.qualified(studio))
        studio.append_receipt("cold-walk", verdict="fail",
                              started_at="2026-09-08T09:00:00Z",
                              completed_at="2026-09-08T09:30:00Z",
                              evidence_ref="run:f015af4a6a0a/cold-walk-rerun.md")
        self.assertNotIn("cold-walk", self.qualified(studio))
        reason = self.report(studio)["cold-walk"].reason
        self.assertIn("supersedes the earlier PASS", reason)
        #: the gate has always refused this history; the two readers now agree
        rows = [row["data"] for row in studio.events()
                if (row.get("data") or {}).get("instrument") == "cold-walk"]
        with self.assertRaises(rv.VerifyRefusal):
            rv.resolve_receipt_set(rows, V195_RUN_UID, V195_CANDIDATE,
                                   required=("cold-walk",))

    def test_a_cure_after_a_failure_still_qualifies_and_runs_are_separate(self):
        """The other side of the precedence rule, so it refuses the right thing
        only. v1.95's own journal IS the cure shape — cold-walk FAIL at row 103,
        PASS at row 108 — and a later row that is not the winner cannot retract
        it. Runs are separate histories, exactly as the gate treats them."""
        studio = self.studio()
        rows = studio.events()
        verdicts = [(row["data"]["verdict"], row["data"]["completed_at"])
                    for row in rows
                    if (row.get("data") or {}).get("instrument") == "cold-walk"]
        self.assertEqual([v for v, _ in verdicts], ["fail", "pass"])
        self.assertIn("cold-walk", self.qualified(studio))
        #: a FAIL belonging to ANOTHER run does not retract this run's winner
        foreign = json.loads(json.dumps(
            [r for r in rows
             if (r.get("data") or {}).get("instrument") == "cold-walk"][-1]))
        foreign["data"].update(release_run_uid="f0159c8504a2", verdict="fail",
                               completed_at="2026-09-09T20:00:00Z")
        self.assertIn("cold-walk",
                      rv.qualified_instruments(rows + [foreign],
                                               evidence_resolvers=studio.resolvers()))

    def test_an_illegal_execution_mode_for_the_instrument_does_not_qualify(self):
        """MUTATION CONTROL. §1: "A standalone external-test remains human"; "A
        first-minute claim is never fulfilled by an automated agent claiming to
        be Mike."

        `_qualify_one` is the ONE place in the tree where REQUIRED_EXECUTION_MODES
        is applied to a live receipt today (`validate_receipt(...,
        enforce_execution_mode=True)`), and it had no test at all: the whole
        suite stayed green with the flag flipped off there. A machine-written row
        calling itself an agent-mode harness PASS would have qualified the
        contract and switched the first-run rule off.
        """
        for instrument, mode, allowed, build in (
                ("cold-walk", "machine", "human or agent", self.studio),
                ("release-harness", "machine", "agent",
                 self.scenario_versioned_studio)):
            with self.subTest(instrument=instrument):
                studio = build()
                self.assertIn(instrument, self.qualified(studio))
                studio.stamp_receipt(instrument, execution_mode=mode)
                #: the EVIDENCE is moved to the same illegal mode, so the
                #: evidence-agreement check cannot be what refuses and the mode
                #: rule is the only thing left standing between this row and a
                #: qualification. (The harness record declares no mode at all,
                #: so only the cold walk's needs moving.)
                if instrument == "cold-walk":
                    studio.rewrite(COLD_WALK_EVIDENCE_UID,
                                   "execution_mode: agent",
                                   f"execution_mode: {mode}")
                self.assertNotIn(instrument, self.qualified(studio))
                reason = self.report(studio)[instrument].reason
                self.assertIn("was refused", reason)
                self.assertIn(f"can only be executed {allowed}", reason)

    # -- what the third leg is bound to (§3) -------------------------------

    def test_the_ledger_reads_the_last_signoff_on_the_node_not_the_first(self):
        """MUTATION CONTROL. v1.95's bc6b17ec carries THREE accepted signoffs —
        00:49:34Z, 00:51:07Z and 01:06:40Z — and the external-test receipt
        reported FAIL between the second and the third. A first-match rule
        therefore reads a signoff written before the instrument's failure and
        still reports 'independently verified'. Driven both ways: the resolver
        directly, and the reason a reader is given."""
        studio = self.studio()
        rows = studio.events()
        signoffs = [row["ts"] for row in rows
                    if row.get("event") == "human_signoff"
                    and row.get("step") == rv.INSTRUMENT_NODES["external-test"]]
        self.assertEqual(len(signoffs), 3)
        chosen = rv._journal_verification(
            rows, "external-test", "", run_uid=V195_RUN_UID,
            traces=rv._run_trace_ids(rows, V195_RUN_UID))
        self.assertEqual(chosen["ts"], signoffs[-1])
        self.assertIn(f"at {signoffs[-1]}",
                      self.report(studio)["external-test"].reason)
        self.assertNotIn(signoffs[0],
                         self.report(studio)["external-test"].reason)

    def test_a_verification_from_another_release_does_not_qualify(self):
        """MUTATION CONTROL. §3's third leg was matched on the instrument's NODE
        alone, so a signoff belonging to a different run verified this one — and
        a multi-journal `events` is the normal case, not an exotic one (§3:
        "Reuse historical evidence for unchanged instrument contracts"). This
        module's rule for receipts is the opposite: "Evidence from another
        release does not transfer."
        """
        studio = self.studio()
        other = self.studio(V196_RUN_DIR, uids=())
        node = rv.INSTRUMENT_NODES["cold-walk"]
        verification_rows = ("human_signoff", "verification_receipt")
        own = [row for row in studio.events() if str(row.get("step")) == node
               and row.get("event") in verification_rows]
        foreign = [row for row in other.events() if str(row.get("step")) == node
                   and row.get("event") in verification_rows]
        self.assertTrue(own and foreign)
        stripped = [row for row in studio.events() if row not in own]
        self.assertNotIn("cold-walk", rv.qualified_instruments(
            stripped, evidence_resolvers=studio.resolvers()))
        spliced = stripped + foreign
        self.assertNotIn("cold-walk", rv.qualified_instruments(
            spliced, evidence_resolvers=studio.resolvers()))
        reason = rv.qualification_report(
            spliced, evidence_resolvers=studio.resolvers())["cold-walk"].reason
        self.assertIn("another release does not transfer", reason)
        self.assertIn(V195_RUN_UID, reason)
        #: and the run's OWN rows still qualify it, so the binding is a
        #: discriminator rather than a rule that never matches
        self.assertIn("cold-walk", rv.qualified_instruments(
            stripped + own, evidence_resolvers=studio.resolvers()))

    def test_a_verification_bound_to_neither_evidence_nor_node_does_not_qualify(self):
        """§3 asks for independent verification OF THE CITED EVIDENCE. A record
        with a verdict, a signer and a timestamp that names neither the evidence
        nor the instrument's node is the shape §3 excludes, and only its sibling
        branch (a record naming OTHER evidence) had a test."""
        studio = self.studio()
        unbound = {"verdict": "pass", "signed_by": "mike-maziarz",
                   "ts": "2026-09-10T00:00:00Z"}
        report = rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification={"cold-walk": unbound})
        self.assertFalse(report["cold-walk"].qualified)
        self.assertIn("binds to neither", report["cold-walk"].reason)
        self.assertIn(rv.INSTRUMENT_NODES["cold-walk"],
                      report["cold-walk"].reason)
        #: naming the node is what makes the same record count
        bound = dict(unbound, step=rv.INSTRUMENT_NODES["cold-walk"])
        self.assertTrue(rv.qualification_report(
            studio.events(), evidence_resolvers=studio.resolvers(),
            independent_verification={"cold-walk": bound})["cold-walk"].qualified)

    # -- the record has to BE the record the receipt cites (§3) -------------

    def test_a_record_the_receipt_does_not_cite_cannot_qualify(self):
        """MUTATION CONTROL, and the module claim it replaces.

        The header used to say "A resolver that is lax … cannot manufacture a
        qualification here". A resolver returning an INVENTED mapping — a uid
        nobody stored, the run and digest copied off the receipt it was handed —
        satisfied every consistency check and qualified two contracts against a
        vault holding no records at all. §3: "Code must check the evidence it
        cites", and CITES is the load-bearing word.
        """
        studio = self.studio(uids=())          # nothing copied: no records
        self.assertEqual(len(list(studio.files.iterdir())), 0)

        def invented(receipt):
            return {"uid": "f015deadbeef", "verdict": "pass",
                    "release_pipeline_run_uid": receipt["release_run_uid"],
                    "package_sha256": receipt["candidate_sha256"],
                    "created_by": "metis-g123",
                    "execution_mode": receipt["execution_mode"]}

        report = rv.qualification_report(
            studio.events(),
            evidence_resolvers={"cold-walk": invented,
                                "external-test": invented})
        for name in ("cold-walk", "external-test"):
            self.assertFalse(report[name].qualified, name)
            self.assertIn("f015deadbeef", report[name].reason)
            self.assertIn("is not the evidence it cites", report[name].reason)
        self.assertEqual(
            rv.select_instruments(
                ["patch"],
                qualified=rv.qualified_instruments(
                    studio.events(),
                    evidence_resolvers={"cold-walk": invented})).excluded, ())

    def test_a_record_about_another_instrument_cannot_qualify_this_one(self):
        """MUTATION CONTROL. §3: "Code must check the evidence it cites" — and
        the ledger checked everything about the cited record except WHICH
        INSTRUMENT it is evidence for.

        Measured on this fixture before the fix: point the cold-walk receipt's
        evidence_ref at f015ab052267 — the governed note for the FOUNDER'S
        EXTERNAL TEST — and the cold-walk contract qualified, reason "cold-walk.1
        qualified: agent-mode PASS … evidence f015ab052267 executed by
        metis-g123". The harness's own test-run record f015fe026fe7 qualified it
        too. Every consistency check passed because the run, the bytes, the
        executor field and the node's signoff are shared facts of ONE RELEASE,
        and not one of them is the instrument.

        Driven through the REAL resolvers: cold-walk's resolves whatever uid its
        receipt names, and external-test's returns whatever sits at the run
        folder's external-test-result.md.
        """
        for uid, owner in ((EXTERNAL_TEST_EVIDENCE_UID, "external-test"),
                           (HARNESS_EVIDENCE_UID, "release-harness")):
            with self.subTest(substituted=uid):
                studio = self.studio()
                self.assertIn("cold-walk", self.qualified(studio))
                studio.stamp_receipt("cold-walk", evidence_ref=uid)
                self.assertNotIn("cold-walk", self.qualified(studio))
                reason = self.report(studio)["cold-walk"].reason
                #: the refusal names BOTH instruments and the record itself
                self.assertIn("not for cold-walk", reason)
                self.assertIn(f"evidence for {owner}", reason)
                self.assertIn(uid, reason)

        #: and the other direction, through the external test's own resolver
        studio = self.studio()
        self.assertIn("external-test", self.qualified(studio))
        studio.substitute_artifact("external-test-result.md",
                                   COLD_WALK_EVIDENCE_UID)
        self.assertNotIn("external-test", self.qualified(studio))
        reason = self.report(studio)["external-test"].reason
        self.assertIn("not for external-test", reason)
        self.assertIn("evidence for cold-walk", reason)

        #: the identification is a discriminator, not a rule that never matches:
        #: each real record still identifies its own instrument
        self.assertEqual(rv.evidence_instruments(
            self.studio().record(HARNESS_EVIDENCE_UID)), ("release-harness",))
        self.assertEqual(rv.evidence_instruments(
            self.studio().record(COLD_WALK_EVIDENCE_UID)), ("cold-walk",))
        self.assertEqual(rv.evidence_instruments(
            self.studio().external_test_resolver({})), ("external-test",))
        #: a record that DECLARES its instruments and measures as nothing is
        #: taken at its word — the forward path for §5's aggregate scenario
        #: evidence, and v1.96's own path (see the next test)
        self.assertEqual(
            rv.evidence_instruments({"evidence_for_instruments": ["cold-walk"]}),
            ("cold-walk",))
        self.assertEqual(rv.evidence_instruments({}), ())
        #: a generic `instrument:` key is NOT a declaration (round-4 review:
        #: it is too easy for a record to carry one meaning something else)
        self.assertEqual(rv.evidence_instruments({"instrument": "release-harness"}),
                         ())

        #: MUTATION CONTROL (round-4 review): a declaration may EXTEND the
        #: measured identity, never CONTRADICT it. One line added to the
        #: harness record — `evidence_for_instruments: [cold-walk]` — made the
        #: declaration replace the measurement and the cold-walk contract
        #: qualified on a harness test-run.
        harness_shape = {"type": "test-run",
                         "harness_mode": "agent-executed package-bound",
                         "journeys": ["a"]}
        self.assertEqual(rv.evidence_instruments(harness_shape),
                         ("release-harness",))
        contradicted = dict(harness_shape,
                            evidence_for_instruments=["cold-walk"])
        self.assertEqual(rv.evidence_instruments(contradicted), ())
        #: v1.96's shape: measures as external-test, declares both — the
        #: declaration extends and both are named, in INSTRUMENTS order
        founder_note = {"type": "note", "tested_by": "mike",
                        "evidence_for_instruments": ["cold-walk",
                                                     "external-test"]}
        self.assertEqual(rv.evidence_instruments(founder_note),
                         ("external-test", "cold-walk"))
        #: and a declaration that names the measured instrument plus an
        #: unknown one keeps only the closed vocabulary
        self.assertEqual(rv.evidence_instruments(
            {"type": "note", "tested_by": "mike",
             "evidence_for_instruments": ["external-test", "made-up"]}),
            ("external-test",))

        #: MUTATION CONTROL (round-4 review): identity is PRESENCE OF A VALUE,
        #: not presence of a key — a blank YAML key identifies nothing
        for empty in (None, "", "   ", [], {}):
            with self.subTest(empty=repr(empty)):
                self.assertEqual(rv.evidence_instruments(
                    {"type": "test-run", "harness_mode": empty,
                     "journeys": empty}), ())
                self.assertEqual(rv.evidence_instruments(
                    {"tested_by": empty, "tested_artifact": empty,
                     "tested_in": empty}), ())
                self.assertEqual(rv.evidence_instruments(
                    {"type": "note", "personas": empty, "gates_passed": empty,
                     "average_score": empty, "raw_walk_verdict": empty}), ())
        #: a falsy VALUE still identifies: `average_score: 0` is a bad walk,
        #: not no walk
        self.assertEqual(rv.evidence_instruments(
            {"type": "note", "average_score": 0}), ("cold-walk",))

        #: MUTATION CONTROL (round-4 review): the governed TYPE half of the
        #: measured identity is load-bearing — a `note` carrying harness fields
        #: is not harness evidence, a `test-run` carrying walk fields is not a
        #: walk, and a record declaring no type at all is identified by its
        #: fields alone
        self.assertEqual(rv.evidence_instruments(
            {"type": "note", "harness_mode": "x", "journeys": ["a"]}), ())
        self.assertEqual(rv.evidence_instruments(
            {"type": "test-run", "personas": ["p"], "gates_passed": "9/9"}), ())
        self.assertEqual(rv.evidence_instruments(
            {"harness_mode": "x", "journeys": ["a"]}), ("release-harness",))

    def test_a_one_sided_scenario_version_pair_does_not_qualify(self):
        """MUTATION CONTROL. §3: "Code must check the evidence it cites."

        `scenario_version_ok` is what holds a receipt and its evidence to the
        SAME scenario, and it had no ledger-level test in either direction: the
        only coverage called the helper with hand-built dicts, so the guard in
        `_qualify_one` could be deleted with the whole suite green. One side
        claiming a version the other does not is a receipt whose word about
        which scenario ran cannot be confirmed — and for release-harness that
        word is the difference between the superseded v1.95 walk and the new
        three-agent contract.
        """
        #: the RECORD declares the current scenario, the RECEIPT is silent
        studio = self.studio(uids=(HARNESS_EVIDENCE_UID,))
        for key, value in (("scenario_version", rv.SCENARIO_VERSION),
                           ("return_coverage", rv.RETURN_COVERAGE_CALENDAR),
                           ("requested_return_date", "2026-09-06"),
                           ("actual_return_date", "2026-09-07")):
            studio.add_frontmatter(HARNESS_EVIDENCE_UID, f'{key}: "{value}"')
        record = self.report(studio)["release-harness"]
        self.assertFalse(record.qualified, record.reason)
        self.assertIn("disagree about which scenario version ran", record.reason)
        self.assertIn(f"((unstated) vs {rv.SCENARIO_VERSION})", record.reason)

        #: and the other way: the RECEIPT is stamped, the RECORD is silent
        other = self.studio(uids=(HARNESS_EVIDENCE_UID,))
        other.stamp_receipt("release-harness",
                            scenario_version=rv.SCENARIO_VERSION)
        second = self.report(other)["release-harness"]
        self.assertFalse(second.qualified, second.reason)
        self.assertIn("disagree about which scenario version ran", second.reason)
        self.assertIn(f"({rv.SCENARIO_VERSION} vs (unstated))", second.reason)

        #: the AGREEING pair is what qualifies, so the refusal above is the
        #: disagreement and not the version
        agreed = self.report(self.scenario_versioned_studio())["release-harness"]
        self.assertTrue(agreed.qualified, agreed.reason)

    def test_evidence_that_names_no_executor_does_not_qualify(self):
        """MUTATION CONTROL. §3 qualifies on evidence of an EXECUTION, and a
        record that names nobody who ran it cannot show one happened.

        The guard had no test: every fixture record carries an executor, so
        `if not executor` could be deleted and the suite stayed green. Here the
        cold-walk record's whole EVIDENCE_EXECUTOR_FIELDS set is stripped, and
        `owner` — the producer field, not an executor field for this instrument
        — is pointed AWAY from the signoff's signer so the independence rule is
        not what refuses. With the guard gone this record qualifies.
        """
        studio = self.studio()
        self.assertIn("cold-walk", self.qualified(studio))
        carried = [field for field in rv.EVIDENCE_EXECUTOR_FIELDS["cold-walk"]
                   if studio.record(COLD_WALK_EVIDENCE_UID).get(field)]
        self.assertTrue(carried, rv.EVIDENCE_EXECUTOR_FIELDS["cold-walk"])
        studio.edit_frontmatter(COLD_WALK_EVIDENCE_UID,
                                owner="talos-t69",
                                **{field: None for field in carried})
        record = studio.record(COLD_WALK_EVIDENCE_UID)
        for field in rv.EVIDENCE_EXECUTOR_FIELDS["cold-walk"]:
            self.assertFalse(record.get(field), field)
        self.assertNotIn("cold-walk", self.qualified(studio))
        reason = self.report(studio)["cold-walk"].reason
        self.assertIn("names no executor", reason)
        #: and the producer really is somebody else, so independence is not the
        #: refusal hiding behind this one
        self.assertEqual(record.get("owner"), "talos-t69")
        self.assertNotEqual(record.get("owner"), "mike-maziarz")

    def test_evidence_whose_mode_disagrees_with_its_receipt_does_not_qualify(self):
        """MUTATION CONTROL. The module header promises the ledger re-checks the
        record's "run uid, candidate digest, executor class, execution mode and
        contract version" itself; the mode axis was the one with no test."""
        studio = self.studio()
        self.assertIn("cold-walk", self.qualified(studio))
        studio.rewrite(COLD_WALK_EVIDENCE_UID,
                       "execution_mode: agent", "execution_mode: machine")
        self.assertNotIn("cold-walk", self.qualified(studio))
        reason = self.report(studio)["cold-walk"].reason
        self.assertIn("'machine'", reason)
        self.assertIn("'agent'", reason)

    def test_every_fabrication_flag_drops_the_instrument(self):
        """MUTATION CONTROL. §3: "a unit fixture or local-fake rehearsal does not
        qualify anything"; §5: "Fake adapters … can never emit qualifying
        agent-mode evidence."

        The only control covered the STRING-marker branch (`harness_mode:
        local-fake`); `_FAKE_EVIDENCE_FLAGS` — the boolean shape a fake adapter
        actually stamps — could be emptied with the suite green.
        """
        self.assertTrue(rv._FAKE_EVIDENCE_FLAGS)
        for flag in rv._FAKE_EVIDENCE_FLAGS:
            with self.subTest(flag=flag):
                studio = self.studio()
                studio.add_frontmatter(COLD_WALK_EVIDENCE_UID, f"{flag}: true")
                self.assertNotIn("cold-walk", self.qualified(studio))
                self.assertIn(flag, self.report(studio)["cold-walk"].reason)

    # -- the first-run rule is derived, never declared (§1, §3) -------------

    def test_first_run_is_derived_from_the_ledger(self):
        studio = self.studio()
        self.assertTrue(rv.first_run_for(self.qualified(studio)))
        self.assertFalse(rv.first_run_for(self.qualified(
            self.scenario_versioned_studio())))

    def test_first_run_none_derives_true_and_upgrades_to_calendar(self):
        """MUTATION CONTROL, the honest half."""
        sel = rv.resolve_selection(plan={"release_claims": ["patch"]},
                                   qualified=self.qualified(self.studio()),
                                   first_run=None)
        self.assertTrue(sel.first_run)
        self.assertEqual(sel.declared_return_mode, "fresh-context")
        self.assertEqual(sel.effective_return_mode, "calendar")

    def test_an_explicit_first_run_false_while_unqualified_is_refused(self):
        """MUTATION CONTROL, the silent-lowering half. §1: "never a default
        that silently lowers verification"."""
        qualified = self.qualified(self.studio())
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_selection(plan={"release_claims": ["patch"]},
                                 qualified=qualified, first_run=False)
        self.assertIn("lower verification", str(caught.exception))

    def test_first_run_false_is_legal_once_the_contract_is_qualified(self):
        sel = rv.resolve_selection(
            plan={"release_claims": ["patch"]},
            qualified=self.qualified(self.scenario_versioned_studio()),
            first_run=False)
        self.assertFalse(sel.first_run)
        self.assertEqual(sel.effective_return_mode, "fresh-context")

    def test_first_run_true_is_always_allowed(self):
        #: Upgrading is never a lowering, so it never needs permission.
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE,
                                    first_run=True)
        self.assertEqual(sel.effective_return_mode, "calendar")

    # -- the contract-version map (§3) -------------------------------------

    def test_qualification_is_per_instrument_and_contract_version(self):
        self.assertEqual(rv.contract_version_for("release-harness"),
                         rv.SCENARIO_VERSION)
        self.assertNotEqual(rv.INSTRUMENT_CONTRACT_VERSIONS["release-harness"],
                            rv.SUPERSEDED_CONTRACT_VERSIONS["release-harness"])
        self.assertEqual(set(rv.INSTRUMENT_CONTRACT_VERSIONS),
                         set(rv.POLICY_EXCLUDABLE))

    def test_the_baseline_instrument_has_no_contract_to_qualify(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.contract_version_for("full-validator")

    def test_silence_attests_the_contract_of_its_day(self):
        #: A record naming no version attests the superseded contract where one
        #: exists, and the current one where the contract never changed.
        self.assertEqual(rv.evidence_contract_version("release-harness", {}),
                         rv.SUPERSEDED_CONTRACT_VERSIONS["release-harness"])
        self.assertEqual(rv.evidence_contract_version("cold-walk", {}),
                         rv.INSTRUMENT_CONTRACT_VERSIONS["cold-walk"])

    def test_scenario_version_ok_pairs_the_receipt_with_its_evidence(self):
        claimed = rv.validate_receipt(receipt(
            "release-harness", execution_mode="agent",
            scenario_version=rv.SCENARIO_VERSION))
        self.assertTrue(rv.scenario_version_ok(
            claimed, {"scenario_version": rv.SCENARIO_VERSION}))
        #: a receipt claiming a version its evidence does not record
        self.assertFalse(rv.scenario_version_ok(claimed, {}))
        #: and both silent is agreement, not a claim
        self.assertTrue(rv.scenario_version_ok(
            rv.validate_receipt(receipt("release-harness",
                                        execution_mode="agent")), {}))

    def test_a_scenario_version_on_a_policy_skip_refuses(self):
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.validate_receipt(policy_skip(
                "release-harness", scenario_version=rv.SCENARIO_VERSION))
        self.assertIn("did not happen", str(caught.exception))

    def test_a_scenario_version_on_the_baseline_instrument_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(receipt("full-validator",
                                        scenario_version=rv.SCENARIO_VERSION))

    def test_the_scenario_version_round_trips(self):
        parsed = rv.validate_receipt(receipt("release-harness",
                                             execution_mode="agent",
                                             scenario_version=rv.SCENARIO_VERSION))
        self.assertEqual(parsed.as_dict()["scenario_version"], rv.SCENARIO_VERSION)
        self.assertEqual(rv.validate_receipt(parsed.as_dict()).scenario_version,
                         rv.SCENARIO_VERSION)


RUN = "a1b2c3d4"
DIGEST = "a" * 64
STAMP = "2026-09-11T12:00:00Z"


def receipt(instrument, **over):
    base = {
        "receipt_kind": rv.RECEIPT_KIND,
        "instrument": instrument,
        "release_run_uid": RUN,
        "candidate_sha256": DIGEST,
        "verdict": "pass",
        "executor_or_attester": "talos-t68",
        "execution_mode": "machine",
        "evidence_ref": f"vault/pipeline-runs/r/{instrument}.md",
        "started_at": "2026-09-11T12:00:00Z",
        "completed_at": "2026-09-11T12:05:00Z",
    }
    base.update(over)
    return base


def policy_skip(instrument, **over):
    """A well-formed claim-policy exclusion."""
    base = receipt(
        instrument,
        verdict="skipped",
        authorized_by="mike",
        execution_mode="machine",
        started_at=STAMP,
        completed_at=STAMP,
        skip_basis=rv.SKIP_BASIS_CLAIM_POLICY,
        policy_plan_ref="plan-f015b7723685",
        policy_version=rv.CLAIM_POLICY_VERSION,
        #: §3's version axis: the exclusion names the contract whose
        #: qualification it rests on, so a later strengthening is legible to the
        #: gate and not only to a human reading the message.
        excluded_contract_version=rv.INSTRUMENT_CONTRACT_VERSIONS.get(instrument, ""),
    )
    base.update(over)
    return base


def human_excusal(instrument, **over):
    """The pre-F1 path: a selected instrument Mike elected not to run."""
    base = receipt(instrument, verdict="skipped", authorized_by="mike")
    base.update(over)
    return base


class ReceiptParity(ReceiptParityWriterCases, PolicyOverlayCases, unittest.TestCase):
    """AC2 — freeze, fire, runner and shadow resolve ONE selected set; policy
    skips are truthful, disclosed and idempotent."""

    # -- the two kinds are not the same fact -------------------------------

    def test_policy_exclusion_and_human_excusal_are_distinguishable(self):
        pol = rv.validate_receipt(policy_skip("cold-walk"))
        hum = rv.validate_receipt(human_excusal("cold-walk"))
        self.assertTrue(pol.is_policy_excluded)
        self.assertFalse(pol.is_explicitly_excused)
        self.assertTrue(hum.is_explicitly_excused)
        self.assertFalse(hum.is_policy_excluded)

    def test_disclosure_groups_them_separately(self):
        resolved = {
            "cold-walk": rv.validate_receipt(policy_skip("cold-walk")),
            "external-test": rv.validate_receipt(human_excusal("external-test")),
        }
        text = "\n".join(rv.disclosure_lines(resolved))
        self.assertIn("NOT APPLICABLE", text)
        self.assertIn("EXCUSED, NOT VERIFIED", text)
        #: The uncomfortable one must still name the instrument a human chose
        #: not to run, and must not absorb the one nobody needed.
        self.assertIn("external-test", text.split("EXCUSED")[1])

    def test_excusal_lines_does_not_absorb_policy_exclusions(self):
        resolved = {"cold-walk": rv.validate_receipt(policy_skip("cold-walk"))}
        self.assertEqual(rv.excusal_lines(resolved), [])
        self.assertEqual(len(rv.policy_excluded(resolved)), 1)

    def test_pre_f1_receipts_still_read_as_explicit_excusals(self):
        #: Backwards compatibility, concretely: a skipped receipt with no
        #: skip_basis is what every release before F1 wrote.
        resolved = {"cold-walk": rv.validate_receipt(human_excusal("cold-walk"))}
        self.assertEqual(len(rv.excusal_lines(resolved)), 1)
        self.assertEqual(rv.policy_excluded(resolved), [])

    # -- a policy skip must prove it was derived ---------------------------

    def test_policy_skip_without_plan_ref_refuses(self):
        with self.assertRaises(rv.VerifyRefusal) as c:
            rv.validate_receipt(policy_skip("cold-walk", policy_plan_ref=""))
        self.assertIn("derivation", str(c.exception).lower())

    def test_policy_skip_without_policy_version_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(policy_skip("cold-walk", policy_version=""))

    def test_policy_skip_with_an_execution_interval_refuses(self):
        #: §2: the timestamp is the DISCLOSURE moment. An interval claims
        #: something ran.
        with self.assertRaises(rv.VerifyRefusal) as c:
            rv.validate_receipt(policy_skip("cold-walk",
                                            completed_at="2026-09-11T12:09:00Z"))
        self.assertIn("interval", str(c.exception).lower())

    def test_policy_skip_must_declare_machine_execution_mode(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(policy_skip("cold-walk", execution_mode="human"))

    def test_skip_basis_on_a_passing_receipt_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(receipt("cold-walk",
                                        skip_basis=rv.SKIP_BASIS_CLAIM_POLICY,
                                        policy_plan_ref="p", policy_version="v"))

    def test_unknown_skip_basis_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(policy_skip("cold-walk", skip_basis="because"))

    def test_policy_fields_round_trip_through_as_dict(self):
        parsed = rv.validate_receipt(policy_skip("cold-walk"))
        out = parsed.as_dict()
        self.assertEqual(out["skip_basis"], rv.SKIP_BASIS_CLAIM_POLICY)
        self.assertEqual(out["policy_version"], rv.CLAIM_POLICY_VERSION)
        self.assertEqual(rv.validate_receipt(out).policy_plan_ref,
                         parsed.policy_plan_ref)

    # -- one selected set, every reader ------------------------------------

    def test_resolver_requires_only_the_selected_set(self):
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        resolved = rv.resolve_receipt_set(
            [receipt("full-validator")], RUN, DIGEST, required=sel.selected)
        self.assertEqual(set(resolved), {"full-validator"})

    def test_resolver_defaults_to_all_four_when_no_selection_is_passed(self):
        #: A caller that forgets the selection gets the STRICTER set. A tiering
        #: bug should cost a redundant run, never a silently unverified release.
        with self.assertRaises(rv.VerifyRefusal):
            rv.resolve_receipt_set([receipt("full-validator")], RUN, DIGEST)

    def test_a_selected_instrument_that_did_not_report_still_refuses(self):
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        with self.assertRaises(rv.VerifyRefusal) as c:
            rv.resolve_receipt_set([receipt("full-validator")], RUN, DIGEST,
                                   required=sel.selected)
        self.assertIn("release-harness", str(c.exception))

    def test_freeze_and_publish_gates_take_the_same_selection(self):
        sel = rv.select_instruments(["first-minute"], qualified=rv.POLICY_EXCLUDABLE)
        rows = [receipt("full-validator"), receipt("external-test",
                                                   execution_mode="human")]
        frozen = rv.assert_ready_to_freeze(rows, RUN, DIGEST, required=sel.selected)
        fired = rv.assert_ready_to_publish(rows, RUN, DIGEST, required=sel.selected)
        self.assertEqual(set(frozen), set(fired))
        self.assertEqual(set(frozen), {"full-validator", "external-test"})

    # -- precedence --------------------------------------------------------

    def test_policy_exclusion_cannot_bury_an_unresolved_failure(self):
        rows = [
            receipt("cold-walk", verdict="fail",
                    completed_at="2026-09-11T11:00:00Z"),
            policy_skip("cold-walk"),
        ]
        with self.assertRaises(rv.VerifyRefusal) as c:
            rv.resolve_receipt_set(rows, RUN, DIGEST, required=("cold-walk",))
        self.assertIn("cannot", str(c.exception).lower())

    def test_a_policy_row_cannot_erase_a_failure_by_reviving_an_earlier_excusal(self):
        """MUTATION CONTROL, and the escape it closes.

        §2: "An unresolved FAIL blocks automatic policy exclusion; only a
        verified cure or the existing explicit human disposition can resolve
        it… choosing a lighter class must not erase a known failure."

        The precedence rule that hands a policy row's win back to an earlier
        excusal ran BEFORE the failure check, so once displaced the winner was
        no longer policy-excluded and the refusal never fired — and the FAIL was
        not the winner either, so the failing-verdict scan never saw it. Adding
        the policy row was what turned a refusing set into a resolving one.
        Here the excusal PRECEDES the failure, so it is not a disposition of it.
        """
        rows = [
            human_excusal("cold-walk", completed_at="2026-09-11T10:00:00Z"),
            receipt("cold-walk", verdict="fail",
                    completed_at="2026-09-11T11:00:00Z"),
            dict(self.skip_row(), started_at="2026-09-11T12:00:00Z",
                 completed_at="2026-09-11T12:00:00Z"),
        ]
        for gate in (rv.resolve_receipt_set, rv.assert_ready_to_freeze,
                     rv.assert_ready_to_publish):
            with self.assertRaises(rv.VerifyRefusal) as caught:
                gate(rows, RUN, DIGEST, required=("cold-walk",))
            self.assertIn("reported a FAIL", str(caught.exception))
        #: the writer-side guard already refused this; the two halves of §2 now
        #: agree, and the gate is the half that ships
        self.assertIsNotNone(rv.blocking_prior_receipt(rows, "cold-walk", DIGEST))

    def test_a_failure_is_still_resolvable_the_two_ways_section_2_allows(self):
        """The other side of the same rule, so it refuses the right thing only.

        §2: "only a verified cure or the existing explicit human disposition
        can resolve it." Both must still pass, or the rule above would be a
        blanket ban on ever re-running a failed instrument — the exact harm the
        v1.90 duplicate-receipt fix already had to undo once.
        """
        failed = receipt("cold-walk", verdict="fail",
                         completed_at="2026-09-11T10:00:00Z")
        cured = rv.resolve_receipt_set(
            [failed, receipt("cold-walk", execution_mode="agent",
                             completed_at="2026-09-11T12:00:00Z")],
            RUN, DIGEST, required=("cold-walk",))
        self.assertEqual(cured["cold-walk"].verdict, "pass")
        disposed = rv.resolve_receipt_set(
            [failed, human_excusal("cold-walk",
                                   completed_at="2026-09-11T12:00:00Z")],
            RUN, DIGEST, required=("cold-walk",))
        self.assertTrue(disposed["cold-walk"].is_explicitly_excused)

    def test_policy_exclusion_after_a_pass_refuses(self):
        #: §2: preserve a valid existing PASS for an optional instrument and
        #: write no policy-skip after it.
        #:
        #: F1 S2 note: the PASS is agent-mode because §1's execution-mode rule
        #: now reaches this reader through `required=` (v1.95 run.jsonl rows
        #: 104/109 are the real agent-mode cold walks). Left at the old
        #: machine-mode placeholder the row would refuse on its MODE and this
        #: test would pass without ever reaching the precedence rule it exists
        #: to prove — so the assertion names the message too.
        rows = [
            receipt("cold-walk", execution_mode="agent",
                    completed_at="2026-09-11T11:00:00Z"),
            policy_skip("cold-walk"),
        ]
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_receipt_set(rows, RUN, DIGEST, required=("cold-walk",))
        self.assertIn("has no meaning", str(caught.exception))

    def test_a_policy_skip_alone_resolves(self):
        #: The row is read, disclosed and counted — for an instrument the
        #: selection EXCLUDED. (`required` is the selected set; a policy row
        #: standing in for a name inside it is refused, two tests down.)
        resolved = rv.resolve_receipt_set(
            [receipt("full-validator"), policy_skip("cold-walk")], RUN, DIGEST,
            required=("full-validator",), excluded=("cold-walk",))
        self.assertTrue(resolved["cold-walk"].is_policy_excluded)

    def test_idempotent_matching_rows_are_not_duplicates(self):
        #: §2 requires retries to reuse matching rows rather than append. Two
        #: identical policy skips must not read as two executions.
        rows = [receipt("full-validator"),
                policy_skip("cold-walk"), policy_skip("cold-walk")]
        resolved = rv.resolve_receipt_set(rows, RUN, DIGEST,
                                          required=("full-validator",),
                                          excluded=("cold-walk",))
        self.assertTrue(resolved["cold-walk"].is_policy_excluded)

    def test_a_policy_row_cannot_stand_for_a_SELECTED_instrument(self):
        """MUTATION CONTROL. §2: "A selected missing or failed result yields a
        named next action or existing disposition request. It never silently
        becomes skipped."

        The reader holds both facts — `required` IS the selected set, and each
        row's `skip_basis` says whether it claims no claim required the
        instrument — and until this check it never compared them. So a machinery
        release, whose own claim selects the harness, froze and fired on a
        NOT APPLICABLE row for it, and the operator's disclosure read "no
        declared release claim requires these" about an instrument the declared
        claim did require. `policy_skip_row` refuses to BUILD that row; §2 says
        "callers never hand-append substitutes", and this is the reader that
        catches the hand-appended one.
        """
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertIn("release-harness", sel.selected)
        hand_written = policy_skip("release-harness")
        rows = [receipt("full-validator"), hand_written]
        for gate in (rv.resolve_receipt_set, rv.assert_ready_to_freeze,
                     rv.assert_ready_to_publish):
            with self.assertRaises(rv.VerifyRefusal) as caught:
                gate(rows, RUN, DIGEST, required=sel.selected)
            self.assertIn("release-harness", str(caught.exception))
            self.assertIn("never silently becomes skipped",
                          str(caught.exception))
        #: the founder's explicit excusal is NOT caught here: that row says a
        #: selected instrument did not run and the release proceeds on his word,
        #: which is the one legal shape and stays loudly disclosed
        excused = rv.resolve_receipt_set(
            [receipt("full-validator"),
             human_excusal("release-harness")], RUN, DIGEST,
            required=("full-validator", "release-harness"))
        self.assertEqual(len(rv.excusal_lines(excused)), 1)

    def test_an_excluded_instrument_owes_a_disclosure_row(self):
        """§2: "Print one grouped NOT APPLICABLE / NOT RUN disclosure at freeze,
        carrying the same data through fire and final reporting." A caller that
        hands over what the policy excluded gets that checked rather than
        assumed."""
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        rows = [receipt("full-validator"), self.skip_row("cold-walk", sel),
                self.skip_row("external-test", sel)]
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_ready_to_freeze(rows, RUN, DIGEST, required=sel.selected,
                                      excluded=sel.excluded)
        self.assertIn("release-harness", str(caught.exception))
        self.assertIn("discloses nothing", str(caught.exception))
        rows.append(self.skip_row("release-harness", sel))
        resolved = rv.assert_ready_to_freeze(rows, RUN, DIGEST,
                                             required=sel.selected,
                                             excluded=sel.excluded)
        self.assertEqual(len(rv.policy_excluded(resolved)), 3)

    def test_a_policy_row_from_another_policy_or_contract_version_refuses(self):
        """MUTATION CONTROL. §1: "A changed claim or policy after freeze cannot
        silently reuse the old evidence." §3: "A material scenario strengthening
        resets qualification for that version."

        Both are properties of the ROW, checked where the row is read: an
        exclusion derived under claim policy f1.0, or under an instrument
        contract that has since been strengthened, was accepted by the freeze
        and the fire under today's policy — the whole basis of the row is a
        qualification that no longer exists.
        """
        stale_policy = policy_skip("cold-walk", policy_version="f1.0")
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_ready_to_freeze([receipt("full-validator"), stale_policy],
                                      RUN, DIGEST, required=("full-validator",))
        self.assertIn("f1.0", str(caught.exception))
        self.assertIn("invalidation", str(caught.exception))

        stale_contract = policy_skip("cold-walk",
                                     excluded_contract_version="cold-walk.0")
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_ready_to_publish([receipt("full-validator"), stale_contract],
                                       RUN, DIGEST, required=("full-validator",))
        self.assertIn("cold-walk.0", str(caught.exception))
        self.assertIn(rv.INSTRUMENT_CONTRACT_VERSIONS["cold-walk"],
                      str(caught.exception))

        silent = policy_skip("cold-walk", excluded_contract_version="")
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.assert_ready_to_freeze([receipt("full-validator"), silent],
                                      RUN, DIGEST, required=("full-validator",))
        self.assertIn("excluded_contract_version", str(caught.exception))
        #: and the field is refused where it would describe a decision nobody
        #: took — on a row that is not a claim-policy exclusion at all
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(receipt("cold-walk",
                                        excluded_contract_version="cold-walk.1"))
        #: nor may the baseline compare be claim-policy excluded at all (§1),
        #: which the gate says in its own words rather than by tripping over a
        #: missing contract version
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.resolve_receipt_set([policy_skip("full-validator")], RUN, DIGEST,
                                   required=())
        self.assertIn("required in every release class", str(caught.exception))

    def test_unknown_instrument_in_a_required_set_refuses(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.resolve_receipt_set([], RUN, DIGEST, required=("not-an-instrument",))

    # -- who is allowed to have executed each instrument (§1) ---------------

    def test_a_machine_mode_external_test_pass_is_refused(self):
        """MUTATION CONTROL. §1: "A standalone external-test remains human";
        "A first-minute claim is never fulfilled by an automated agent claiming
        to be Mike"."""
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.validate_receipt(receipt("external-test",
                                        execution_mode="machine"),
                                enforce_execution_mode=True)
        self.assertIn("can only be executed human", str(caught.exception))

    def test_an_agent_mode_external_test_pass_is_refused(self):
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(receipt("external-test", execution_mode="agent"),
                                enforce_execution_mode=True)

    def test_a_human_mode_external_test_pass_is_accepted(self):
        parsed = rv.validate_receipt(receipt("external-test",
                                             execution_mode="human"),
                                     enforce_execution_mode=True)
        self.assertEqual(parsed.execution_mode, "human")

    def test_the_selected_set_reader_carries_the_mode_rule_to_freeze_and_fire(self):
        """§1's rule reaches the gates through the one resolver, not by each
        gate remembering it."""
        sel = rv.select_instruments(["first-minute"],
                                    qualified=rv.POLICY_EXCLUDABLE)
        rows = [receipt("full-validator"),
                receipt("external-test", execution_mode="machine")]
        for gate in (rv.assert_ready_to_freeze, rv.assert_ready_to_publish):
            with self.assertRaises(rv.VerifyRefusal):
                gate(rows, RUN, DIGEST, required=sel.selected)

    def test_the_mode_rule_is_opt_in_and_that_is_a_disclosed_gap(self):
        """PINNED SEAM, flipped deliberately at F1 step 5b (Talos T75, 2026-09-13;
        Argus's 5b answer 3: "wire freeze and publish selected-set readers
        together"). Read this before believing where §1's mode rule reaches.

        `enforce_execution_mode` still defaults to False, and 9e7003b1.py's
        receipt writer still validates with the default. What changed: the two
        LIVE doors now pass the run's BOUND selection — tropo-freeze-release-
        candidate.py's `decide()` and tropo-publish-release.py's
        `require_ac7_receipt_set()` both read it through
        `release_applicability.bound_selection` + `selection_gate_kwargs` — so
        for a release run whose claim policy was bound at bootstrap (5a), a
        machine-mode external-test PASS is REFUSED at freeze and at fire. A run
        with no verified binding (pre-F1, or never bound) still gets the fixed
        four with no mode rule, exactly as before; that is the disclosed seam
        that remains, and the third reader, lib/release_capsule_contract.py's
        release-entry validator, is still on the pre-F1 rule by design — step
        7's, named in test_f1_step5b_legs_and_produce_key.

        The inversion below is kept pinned: a caller that omits `required`
        gets the fixed four AND no mode rule, which is looser than passing the
        selection. It is what the doors do for an unbound run, and it is what
        `test_ac07_verify_receipt_vocabulary.py`'s four machine-mode fixtures
        rely on; flipping the default is a separate reviewed edit.
        """
        default = inspect.signature(
            rv.validate_receipt).parameters["enforce_execution_mode"].default
        self.assertIs(default, False)
        #: the rule itself works — it is reachable, not broken
        rv.validate_receipt(receipt("external-test", execution_mode="machine"))
        with self.assertRaises(rv.VerifyRefusal):
            rv.validate_receipt(receipt("external-test", execution_mode="machine"),
                                enforce_execution_mode=True)
        #: and any caller that passes a claim-tiered selection gets it
        with self.assertRaises(rv.VerifyRefusal):
            rv.assert_ready_to_freeze(
                [receipt("full-validator"),
                 receipt("external-test", execution_mode="machine")],
                RUN, DIGEST, required=("full-validator", "external-test"))

        #: THE INVERSION THE SEAM CREATES, pinned rather than left implicit.
        #: `resolve_receipt_set`'s own comment says a caller that forgets the
        #: selection gets the STRICTER set — true of the instrument SET and
        #: false on this axis: omitting `required` also omits the mode rule, so
        #: the identical rows resolve. Passing the selection is therefore
        #: stricter than omitting it, which is the opposite of the principle,
        #: and today's production doors are all on the loose side.
        rows = [receipt("full-validator"), receipt("release-harness"),
                receipt("cold-walk"),
                receipt("external-test", execution_mode="machine")]
        resolved = rv.assert_ready_to_freeze(rows, RUN, DIGEST)
        self.assertEqual(resolved["external-test"].execution_mode, "machine")
        self.assertEqual(rv.assert_ready_to_publish(rows, RUN, DIGEST).keys(),
                         resolved.keys())
        with self.assertRaises(rv.VerifyRefusal):
            rv.assert_ready_to_freeze(rows, RUN, DIGEST,
                                      required=rv.INSTRUMENTS)

    def test_the_mode_table_matches_every_real_passing_receipt(self):
        """The table is measured, not invented: every PASS in the two canonical
        journals satisfies it. A table that refused real history would be
        rewriting a completed release, which §1 forbids."""
        seen = 0
        for run_dir in (V195_RUN_DIR, V196_RUN_DIR):
            for line in (run_dir / "run.jsonl").read_text(
                    encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                data = row.get("data") or {}
                if data.get("receipt_kind") != rv.RECEIPT_KIND:
                    continue
                if data.get("verdict") != "pass":
                    continue
                seen += 1
                self.assertTrue(
                    rv.execution_mode_ok(data["instrument"],
                                         data["execution_mode"]),
                    f"{run_dir.name}: {data['instrument']} passed in "
                    f"{data['execution_mode']} mode")
        self.assertGreaterEqual(seen, 8)

    def test_a_failed_or_excused_receipt_is_not_held_to_the_execution_mode(self):
        #: v1.95 run.jsonl row 74 is a real machine-written release-harness
        #: FAIL (the checker refusing), and v1.96 rows 78/93 are human-mode
        #: excusals. Neither describes an execution.
        rv.validate_receipt(receipt("release-harness", verdict="fail"),
                            enforce_execution_mode=True)
        rv.validate_receipt(human_excusal("release-harness",
                                          execution_mode="human"),
                            enforce_execution_mode=True)

    # -- the one policy-skip constructor (§2) ------------------------------

    def patch_selection(self):
        return rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)

    def skip_row(self, instrument="cold-walk", selection=None, **over):
        #: `qualified` is the LEDGER's answer and is a required argument of the
        #: producer — §2's "has earned first-run qualification" cannot be
        #: checked against the selection's own field, which is the object under
        #: verification. The default here matches `patch_selection`'s.
        kwargs = dict(run_uid=RUN, candidate_sha256=DIGEST,
                      selection=selection or self.patch_selection(),
                      qualified=rv.POLICY_EXCLUDABLE,
                      policy_plan_ref="f015b7723685", evaluator="talos-t69",
                      authorized_by="mike-maziarz",
                      evidence_ref="run:f015b1e561d9/declaration-snapshot.json",
                      at=STAMP)
        kwargs.update(over)
        return rv.policy_skip_row(instrument, **kwargs)

    def test_the_constructor_builds_a_row_the_freeze_gate_accepts(self):
        sel = self.patch_selection()
        rows = [receipt("full-validator"), self.skip_row("cold-walk", sel),
                self.skip_row("external-test", sel),
                self.skip_row("release-harness", sel)]
        resolved = rv.resolve_receipt_set(rows, RUN, DIGEST,
                                          required=sel.selected)
        self.assertEqual(set(resolved), set(rv.INSTRUMENTS))
        self.assertEqual(len(rv.policy_excluded(resolved)), 3)
        self.assertEqual(rv.excusal_lines(resolved), [])
        self.assertIn("NOT APPLICABLE", "\n".join(rv.disclosure_lines(resolved)))

    # -- one receipt history, one interpretation (f015477b850b) -----------

    def test_producer_and_reader_read_one_receipt_history(self):
        """MUTATION CONTROL. Argus A179's spot check (f015477b850b, item 2):
        `blocking_prior_receipt` cleared a FAIL on a later `skipped` row with no
        policy basis — including an UNSIGNED one that `validate_receipt`
        refuses — so the producer would prepare a policy exclusion the reader
        then rejected ("an excusal nobody signed is a missing receipt, not a
        skip"). Four separate interpretations of the same rows, and they
        disagreed.

        The invariant this pins: the producer says a policy row may be written
        (no blocker) EXACTLY when the reader accepts that row on top of the
        same history. Asserted per history, both directions, through the real
        functions.
        """
        t = lambda m: f"2026-09-11T12:{m:02d}:00Z"
        fail = receipt("cold-walk", verdict="fail", execution_mode="human",
                       completed_at=t(10))
        unsigned = receipt("cold-walk", verdict="skipped", execution_mode="human",
                           started_at=t(20), completed_at=t(20))
        signed = human_excusal("cold-walk", execution_mode="human",
                               started_at=t(30), completed_at=t(30))
        passed = receipt("cold-walk", verdict="pass", execution_mode="human",
                         completed_at=t(40))
        policy = policy_skip("cold-walk", started_at=t(50), completed_at=t(50))
        malformed_fail = dict(fail, evidence_ref="")
        histories = {
            "fail then unsigned skip": ([fail, unsigned], True),
            "fail then signed excusal": ([fail, signed], False),
            "fail then later pass": ([fail, passed], True),
            "fail then a policy row": ([fail, policy], True),
            "pass alone": ([passed], True),
            "signed excusal alone": ([signed], False),
            "policy row alone (a retry)": ([policy], False),
            "malformed fail": ([malformed_fail], True),
            "malformed fail then signed excusal": ([malformed_fail, signed], True),
            "nothing": ([], False),
        }
        sel = self.patch_selection()
        for label, (rows, expect_blocker) in histories.items():
            with self.subTest(history=label):
                blocker = rv.blocking_prior_receipt(rows, "cold-walk", DIGEST,
                                                    release_run_uid=RUN)
                self.assertEqual(blocker is not None, expect_blocker,
                                 f"producer: {blocker}")
                full = ([receipt("full-validator")] + list(rows)
                        + [self.skip_row("cold-walk", sel, at=t(59))])
                try:
                    resolved = rv.resolve_receipt_set(
                        full, RUN, DIGEST, required=sel.selected,
                        excluded=("cold-walk",))
                    reader_accepts = True
                    standing = resolved["cold-walk"]
                except rv.VerifyRefusal as exc:
                    reader_accepts = False
                    standing = str(exc)
                self.assertEqual(reader_accepts, not expect_blocker,
                                 f"reader: {standing}")
        #: and the walk is scoped to one run when asked: another run's PASS
        #: on the same bytes is not this run's history
        foreign = receipt("cold-walk", verdict="pass", execution_mode="human",
                          release_run_uid="b2c3d4e5", completed_at=t(45))
        self.assertIsNone(rv.blocking_prior_receipt([foreign], "cold-walk",
                                                    DIGEST, release_run_uid=RUN))
        self.assertIsNotNone(rv.blocking_prior_receipt([foreign], "cold-walk",
                                                       DIGEST))

    def test_matching_prior_receipt_reads_claim_policy_retries_only(self):
        """MUTATION CONTROL. Argus A179's spot check (f015477b850b, item 3):
        the retry matcher keyed on instrument/run/bytes/verdict and the policy
        fields, so an old-scenario release-harness PASS came back as the
        "retry" of a NEW-scenario PASS on the same run and bytes — which §6
        forbids ("A stronger attempt is allowed for identical bytes/version
        and retained alongside the earlier attempt, never suppressed as a
        duplicate"). §2's "retries reuse matching rows" is about the rows
        freeze materializes, so the helper now reads claim-policy rows only
        and refuses the question for anything else.
        """
        old = receipt("release-harness", execution_mode="agent",
                      scenario_version="release-harness.v1.95-agent-walk",
                      evidence_ref="vault/files/f015fe026fe7.md")
        new = receipt("release-harness", execution_mode="agent",
                      scenario_version=rv.SCENARIO_VERSION,
                      evidence_ref="vault/files/new-scenario.md",
                      completed_at="2026-09-11T13:00:00Z")
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.matching_prior_receipt([old], new)
        self.assertIn("never a retry", str(caught.exception))
        #: an ordinary FAIL or human excusal is not a retry either
        for row in (receipt("cold-walk", verdict="fail"),
                    human_excusal("cold-walk")):
            with self.subTest(verdict=row["verdict"], basis=row.get("skip_basis")):
                with self.assertRaises(rv.VerifyRefusal):
                    rv.matching_prior_receipt([row], dict(row))
        #: the narrow question still has its answer: a policy row is matched
        #: by an identical policy row and by nothing that differs on the
        #: policy identity
        row = policy_skip("cold-walk")
        self.assertEqual(rv.matching_prior_receipt([row], dict(row)), row)
        self.assertIsNone(rv.matching_prior_receipt(
            [row], dict(row, policy_version="f1.99")))
        self.assertIsNone(rv.matching_prior_receipt(
            [row], dict(row, excluded_contract_version="cold-walk.2")))
        self.assertIsNone(rv.matching_prior_receipt([old], dict(row)))

    def test_the_constructor_refuses_a_selected_instrument(self):
        """MUTATION CONTROL 1 of 3."""
        sel = rv.select_instruments(["machinery"], qualified=rv.POLICY_EXCLUDABLE)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("release-harness", sel)
        self.assertIn("SELECTED", str(caught.exception))

    def test_the_constructor_refuses_an_unqualified_contract(self):
        """MUTATION CONTROL 2 of 3. §2: "The producer verifies that the
        exclusion is derived from the locked claims and has earned first-run
        qualification"."""
        sel = rv.select_instruments(["patch"], qualified=("cold-walk",))
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("release-harness", sel, qualified=("cold-walk",))
        self.assertIn("first-run", str(caught.exception))
        #: and the ledger — not the selection's own field — is what says so
        self.assertIn("qualification ledger", str(caught.exception))

    def test_the_constructor_refuses_an_empty_authorized_by(self):
        """MUTATION CONTROL 3 of 3. §2: never invented from a default string."""
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row(authorized_by="")
        self.assertIn("authorized_by", str(caught.exception))

    def test_the_constructor_refuses_the_baseline_instrument(self):
        with self.assertRaises(rv.VerifyRefusal):
            self.skip_row("full-validator")

    def test_the_constructor_refuses_a_historical_selection(self):
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("cold-walk", rv.historical_selection())
        self.assertIn("historical", str(caught.exception))

    def test_the_row_binds_the_locked_snapshot_and_the_policy_identity(self):
        row = self.skip_row()
        self.assertIn("declaration-snapshot.json", row["evidence_ref"])
        self.assertIn(rv.CLAIM_POLICY_VERSION, row["evidence_ref"])
        self.assertIn("f015b7723685", row["evidence_ref"])
        self.assertEqual(row["policy_version"], rv.CLAIM_POLICY_VERSION)

    def test_the_row_is_a_disclosure_moment_not_an_interval(self):
        row = self.skip_row()
        self.assertEqual(row["started_at"], row["completed_at"])
        self.assertEqual(row["execution_mode"], "machine")
        self.assertEqual(row["executor_or_attester"], "talos-t69")

    def test_the_row_says_no_instrument_ran(self):
        row = self.skip_row()
        self.assertIn("no instrument ran", row["message"])
        self.assertIn("cold-walk", row["message"])

    def test_the_constructor_refuses_a_row_it_could_not_validate(self):
        with self.assertRaises(rv.VerifyRefusal):
            self.skip_row(run_uid="not-a-uid")

    def test_the_constructor_re_derives_instead_of_believing_the_selection(self):
        """MUTATION CONTROL. §2: "The producer verifies that the exclusion is
        derived from the locked claims."

        ClaimSelection is a plain frozen dataclass with no validation, so an
        incoherent one is constructible — and the constructor read its
        `selected`/`excluded`/`unqualified` tuples without ever re-deriving them
        from `claims`. The row it built said, in the message a reader sees, that
        no declared claim required release-harness while the live policy
        selected it. The realistic path is a writer reconstituting a selection
        from the lock snapshot's stored fields instead of calling
        `selection_for_run`.
        """
        forged = rv.ClaimSelection(
            claims=("machinery",), selected=("full-validator",),
            excluded=("release-harness", "external-test", "cold-walk"),
            reasons={name: "reconstituted from the lock snapshot"
                     for name in rv.INSTRUMENTS},
            declared_return_mode="fresh-context",
            effective_return_mode="fresh-context",
            policy_version=rv.CLAIM_POLICY_VERSION, historical=False,
            unqualified=(), first_run=False)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("release-harness", forged)
        self.assertIn("not what its own claims evaluate to",
                      str(caught.exception))
        #: and the live policy really does select it, which is what makes both
        #: sentences of that row false
        self.assertIn("release-harness",
                      rv.select_instruments(["machinery"],
                                            qualified=rv.POLICY_EXCLUDABLE).selected)

    def test_the_producer_checks_the_ledger_not_the_selections_own_field(self):
        """MUTATION CONTROL. §2: "The producer verifies that the exclusion is
        derived from the locked claims AND has earned first-run qualification."

        The second clause used to be checked against `selection.unqualified` —
        a field of the object under verification — and the re-derivation took
        its notion of what was qualified from that SAME field. Both sides moved
        together, so an internally coherent selection declaring `unqualified=()`
        while the three-agent contract had never run produced a NOT APPLICABLE
        row for it, and the freeze accepted the set. The ledger's answer is now
        a separate, required argument, so the two can disagree — and when they
        do, the ledger wins.
        """
        forged = rv.ClaimSelection(
            claims=("patch",), selected=("full-validator",),
            excluded=("release-harness", "external-test", "cold-walk"),
            reasons={name: "reconstituted from the lock snapshot"
                     for name in rv.INSTRUMENTS},
            declared_return_mode="fresh-context",
            effective_return_mode="fresh-context",
            policy_version=rv.CLAIM_POLICY_VERSION, historical=False,
            unqualified=(), first_run=False)
        #: the honest ledger answer for a Studio where nothing has qualified
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("release-harness", forged, qualified=())
        self.assertIn("first-run", str(caught.exception))
        self.assertTrue(rv.first_run_for(()))

        #: THE SAME SELECTION BUILDS once the ledger says the contract earned
        #: it, so the refusal above is the ledger's answer and not a constant.
        #: (The row still has to be for an instrument the claims excluded — this
        #: one is, under a ledger that qualifies all three.)
        self.assertEqual(
            self.skip_row("release-harness",
                          rv.select_instruments(["patch"],
                                                qualified=rv.POLICY_EXCLUDABLE),
                          qualified=rv.POLICY_EXCLUDABLE)["instrument"],
            "release-harness")

        #: A selection that disagrees with the ledger on ANY excludable contract
        #: cannot authorize a row at all: the re-derivation runs against the
        #: ledger, so a mismatch surfaces as a different selected/excluded set.
        honest = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            rv.policy_skip_row(
                "cold-walk", run_uid=RUN, candidate_sha256=DIGEST,
                selection=honest, qualified=("release-harness", "external-test"),
                policy_plan_ref="f015b7723685", evaluator="talos-t69",
                authorized_by="mike-maziarz", evidence_ref="run:s", at=STAMP)
        self.assertIn("not what its own claims evaluate to",
                      str(caught.exception))
        self.assertIn("cold-walk", str(caught.exception))

        #: the ledger's richer shape is accepted and READ, not just counted: a
        #: qualification_report record whose contract version is not the live
        #: one does not qualify anything
        stale_report = {
            "cold-walk": rv.QualificationRecord(
                instrument="cold-walk", contract_version="cold-walk.0",
                qualified=True, reason="qualified under the previous contract"),
        }
        self.assertEqual(rv.qualified_names(stale_report), frozenset())
        current_report = {
            name: rv.QualificationRecord(
                instrument=name, contract_version=rv.contract_version_for(name),
                qualified=True, reason="qualified")
            for name in rv.POLICY_EXCLUDABLE}
        self.assertEqual(rv.qualified_names(current_report),
                         frozenset(rv.POLICY_EXCLUDABLE))
        self.assertEqual(
            self.skip_row("cold-walk", qualified=current_report)["instrument"],
            "cold-walk")

    def test_the_row_names_the_contract_version_its_exclusion_rests_on(self):
        """§3: "A material scenario strengthening resets qualification for that
        version." The row's basis is a PARTICULAR contract having qualified, and
        until it was a validated field that fact lived only in the prose
        `message`, where no reader at fire could check it."""
        row = self.skip_row("cold-walk")
        self.assertEqual(row["excluded_contract_version"],
                         rv.contract_version_for("cold-walk"))
        parsed = rv.validate_receipt(row)
        self.assertEqual(parsed.excluded_contract_version,
                         rv.INSTRUMENT_CONTRACT_VERSIONS["cold-walk"])
        self.assertEqual(
            rv.validate_receipt(parsed.as_dict()).excluded_contract_version,
            parsed.excluded_contract_version)
        #: and the grouped disclosure carries it to the reader
        resolved = {"cold-walk": parsed}
        self.assertIn(rv.contract_version_for("cold-walk"),
                      "\n".join(rv.disclosure_lines(resolved)))

    def test_the_constructor_refuses_a_selection_whose_bound_modes_are_a_lie(self):
        """The return-mode axis of the same re-derivation, and the one the
        excluded-set axis cannot reach.

        §1 binds the declared AND effective modes to the evaluated policy, and
        the row's whole legality is that it derives from that evaluation. A
        selection reporting the first-run rule as engaged while carrying the
        un-upgraded mode is not an evaluation of anything.

        What this check CANNOT see is stated plainly in `_assert_derived_selection`
        and worth repeating here: the qualification ledger is not reachable from
        this module (no I/O by construction), so `unqualified` is taken on the
        selection's word — in the safe direction, since under-reporting it
        produces a different selected set and refuses on that axis instead.
        """
        honest = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        forged = rv.ClaimSelection(
            claims=honest.claims, selected=honest.selected,
            excluded=honest.excluded, reasons=honest.reasons,
            declared_return_mode="fresh-context",
            effective_return_mode="fresh-context",
            policy_version=honest.policy_version, historical=False,
            unqualified=(), first_run=True)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("cold-walk", forged)
        self.assertIn("effective_return_mode", str(caught.exception))
        #: and a stale policy version cannot authorize a row under this one
        stale = rv.ClaimSelection(
            claims=honest.claims, selected=honest.selected,
            excluded=honest.excluded, reasons=honest.reasons,
            declared_return_mode=honest.declared_return_mode,
            effective_return_mode=honest.effective_return_mode,
            policy_version="f1.0", historical=False,
            unqualified=honest.unqualified, first_run=honest.first_run)
        with self.assertRaises(rv.VerifyRefusal) as caught:
            self.skip_row("cold-walk", stale)
        self.assertIn("policy_version", str(caught.exception))

    def test_a_selection_that_came_from_the_policy_still_builds_its_rows(self):
        #: The re-derivation must not become a ban: every shape the real
        #: dispatcher produces still builds, through both of its branches.
        through_plan = rv.resolve_selection(
            plan={"release_claims": ["patch"]}, qualified=rv.POLICY_EXCLUDABLE)
        through_run = rv.resolve_selection(
            run={rv.RUN_CLAIMS_KEY: ["first-minute"]},
            qualified=rv.POLICY_EXCLUDABLE)
        for selection, names in ((through_plan, through_plan.excluded),
                                 (through_run, through_run.excluded)):
            for name in names:
                self.assertEqual(
                    self.skip_row(name, selection)["instrument"], name)
        #: including one evaluated while a contract is still unqualified, where
        #: the first-run rule is engaged
        partial = rv.select_instruments(["patch"], qualified=("cold-walk",))
        self.assertTrue(partial.first_run)
        self.assertEqual(
            self.skip_row("cold-walk", partial,
                          qualified=("cold-walk",))["instrument"],
            "cold-walk")

    # -- who the receipt says attested it, measured (§1) --------------------

    def test_a_human_instrument_receipt_is_attested_by_the_writer_not_the_founder(self):
        """Pinned because the opposite rule was proposed and is refuted by both
        canonical journals.

        §1's "a first-minute claim is never fulfilled by an automated agent
        claiming to be Mike" is enforced ON THE EVIDENCE by the qualification
        ledger, because that is where the human's name lives (`tested_by: mike`).
        The RECEIPT's `executor_or_attester` is the party that attested the row
        into the journal, and on a human instrument that is always the runtime
        writer: v1.95 row 99 and v1.96 row 108 both record an external-test PASS
        in human mode attested by a metis generation. Refusing that shape at the
        gate would rewrite two completed releases, which §1 forbids in the same
        breath.
        """
        seen = 0
        for run_dir in (V195_RUN_DIR, V196_RUN_DIR):
            for line in (run_dir / "run.jsonl").read_text(
                    encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                data = (json.loads(line).get("data") or {})
                if (data.get("receipt_kind") != rv.RECEIPT_KIND
                        or data.get("instrument") != "external-test"
                        or data.get("verdict") != "pass"):
                    continue
                seen += 1
                self.assertEqual(data["execution_mode"], "human")
                #: an agent identity by the ledger's own shape test …
                self.assertTrue(
                    rv._AGENT_IDENTITY.match(data["executor_or_attester"]),
                    data["executor_or_attester"])
                #: … and the gate accepts it, with §1's rule switched on
                rv.validate_receipt(data, enforce_execution_mode=True)
        self.assertEqual(seen, 2)

    # -- precedence, both directions (§2) ----------------------------------

    def test_a_retry_finds_its_matching_row_instead_of_appending(self):
        first = self.skip_row()
        rows = [receipt("full-validator"), first]
        again = self.skip_row()
        self.assertEqual(rv.matching_prior_receipt(rows, again), first)

    def test_a_row_under_another_policy_version_is_not_a_retry(self):
        rows = [self.skip_row()]
        for field, value in (("policy_version", "f1.0"),
                             ("excluded_contract_version", "cold-walk.0")):
            with self.subTest(field=field):
                #: a row derived under a different claim policy OR a different
                #: instrument contract records a different fact; reusing it as
                #: a retry would carry the older qualification forward under
                #: the newer contract's name
                self.assertIsNone(rv.matching_prior_receipt(
                    rows, dict(rows[0], **{field: value})), field)

    def test_a_row_for_other_bytes_or_another_run_is_not_a_retry(self):
        """MUTATION CONTROL. §2: "retries reuse matching rows" — and the run and
        the digest are the identity of a receipt everywhere else in this module
        ("Evidence from another release does not transfer").

        The matcher's key tuple could be shortened to drop both fields with the
        whole suite green: the existing tests varied only policy_version. This
        is the writer-side primitive the freeze path calls BEFORE appending, so
        a blind matcher reuses a foreign row in the runtime.
        """
        row = self.skip_row()
        for field, value in (("candidate_sha256", "b" * 64),
                             ("release_run_uid", "f0159c8504a2"),
                             ("instrument", "external-test"),
                             ("verdict", "pass")):
            with self.subTest(field=field):
                self.assertIsNone(
                    rv.matching_prior_receipt([dict(row, **{field: value})], row),
                    field)
        #: and the unchanged row still matches, so the test proves a
        #: discriminator rather than a matcher that never matches
        self.assertIsNotNone(rv.matching_prior_receipt([row], self.skip_row()))

    def test_matching_ignores_journal_rows_that_are_not_receipts(self):
        rows = [{"event": "step_started", "data": {"step_owner_role": "talos"}},
                {"event": "release-verification-receipt", "data": self.skip_row()}]
        self.assertIsNotNone(rv.matching_prior_receipt(rows, self.skip_row()))

    def test_a_valid_pass_blocks_a_later_policy_skip(self):
        """MUTATION CONTROL. §2: preserve any valid existing PASS for an
        optional instrument and write no policy-skip after it."""
        rows = [receipt("cold-walk", execution_mode="agent")]
        blocker = rv.blocking_prior_receipt(rows, "cold-walk", DIGEST)
        self.assertIsNotNone(blocker)
        self.assertEqual(blocker["verdict"], "pass")

    def test_an_unresolved_failure_blocks_automatic_exclusion(self):
        rows = [receipt("cold-walk", verdict="fail")]
        self.assertIsNotNone(rv.blocking_prior_receipt(rows, "cold-walk", DIGEST))

    def test_a_failure_on_other_bytes_does_not_block_these(self):
        rows = [receipt("cold-walk", verdict="fail", candidate_sha256="b" * 64)]
        self.assertIsNone(rv.blocking_prior_receipt(rows, "cold-walk", DIGEST))

    def test_a_human_disposition_clears_the_block_a_policy_row_cannot(self):
        failed = receipt("cold-walk", verdict="fail",
                         completed_at="2026-09-11T10:00:00Z")
        excused = human_excusal("cold-walk", completed_at="2026-09-11T11:00:00Z")
        self.assertIsNone(rv.blocking_prior_receipt([failed, excused],
                                                    "cold-walk", DIGEST))
        #: and the policy row does NOT clear it — that is the re-tiering
        #: escape §2 closes.
        policy = dict(self.skip_row(), completed_at="2026-09-11T11:00:00Z",
                      started_at="2026-09-11T11:00:00Z")
        self.assertIsNotNone(rv.blocking_prior_receipt([failed, policy],
                                                       "cold-walk", DIGEST))

    def test_a_prior_explicit_excusal_still_reads_excused(self):
        """MUTATION CONTROL. §2: "A prior explicit skip remains explicitly
        excused unless superseded by real passing execution." A later policy
        row is LATER, not stronger, and must not relabel it NOT APPLICABLE."""
        rows = [
            human_excusal("cold-walk", completed_at="2026-09-11T11:00:00Z"),
            dict(self.skip_row(), started_at="2026-09-11T12:00:00Z",
                 completed_at="2026-09-11T12:00:00Z"),
        ]
        resolved = rv.resolve_receipt_set(rows, RUN, DIGEST,
                                          required=("cold-walk",))
        self.assertTrue(resolved["cold-walk"].is_explicitly_excused)
        self.assertFalse(resolved["cold-walk"].is_policy_excluded)
        text = "\n".join(rv.disclosure_lines(resolved))
        self.assertIn("EXCUSED, NOT VERIFIED", text)
        self.assertNotIn("NOT APPLICABLE", text)

    def test_the_block_answer_does_not_depend_on_the_order_rows_arrive_in(self):
        """MUTATION CONTROL. §2's precedence is chronological, and
        `blocking_prior_receipt` sorts by `completed_at` to make it so — a sort
        every existing test was blind to, because each handed it rows already in
        order. Delete the sort and the same three rows give two different §2
        answers depending on how the caller assembled them.

        The canonical journal is append-only and arrives chronological; the
        exposure is the caller that FILTERS or re-assembles rows, which is
        exactly what the freeze-path writer does before asking this question.
        """
        failed = receipt("cold-walk", verdict="fail",
                         completed_at="2026-09-11T10:00:00Z")
        excused = human_excusal("cold-walk",
                                completed_at="2026-09-11T11:00:00Z")
        #: a human disposition AFTER the failure clears it, in either order
        self.assertIsNone(rv.blocking_prior_receipt([failed, excused],
                                                    "cold-walk", DIGEST))
        self.assertIsNone(rv.blocking_prior_receipt([excused, failed],
                                                    "cold-walk", DIGEST))
        #: and an excusal written BEFORE the failure disposes of nothing, in
        #: either order — the fail still blocks
        early = human_excusal("cold-walk", completed_at="2026-09-11T09:00:00Z")
        for rows in ([early, failed], [failed, early]):
            blocker = rv.blocking_prior_receipt(rows, "cold-walk", DIGEST)
            self.assertIsNotNone(blocker, rows)
            self.assertEqual(blocker["verdict"], "fail")

    def test_an_excusal_is_not_blocking_but_still_wins_on_read(self):
        #: The two halves are deliberately different: nothing forbids writing
        #: the row, and writing it changes nothing about what the reader sees.
        excused = human_excusal("cold-walk", completed_at="2026-09-11T11:00:00Z")
        self.assertIsNone(rv.blocking_prior_receipt([excused], "cold-walk",
                                                    DIGEST))

    def test_a_real_pass_does_supersede_a_prior_excusal(self):
        #: The one thing §2 says DOES supersede an excusal.
        rows = [
            human_excusal("cold-walk", completed_at="2026-09-11T10:00:00Z"),
            receipt("cold-walk", execution_mode="agent",
                    completed_at="2026-09-11T12:00:00Z"),
        ]
        resolved = rv.resolve_receipt_set(rows, RUN, DIGEST,
                                          required=("cold-walk",))
        self.assertEqual(resolved["cold-walk"].verdict, "pass")


class PreflightContract(PreflightContractCases, unittest.TestCase):
    """AC4 — the requirements view and the no-seal scratch preflight.

    The cases live in `f1_s9_cases.PreflightContractCases`; this class exists
    to give them the name AC4's verify command names. Nothing is authored
    here on purpose: a second body beside the mixin is how the two copies
    start disagreeing.
    """


class ReleaseComposition(ReleaseCompositionCases, LegsAndProduceKeyCases,
                         AdoptionCases, unittest.TestCase):
    """AC7, the composed path (Argus A179 r4.1 correction 3): the real lock's
    answer, bound by the real bootstrap, materialized by the real writer,
    projected by the engine and walked by the real walker — and, at step 5b,
    the leg and produce-key cases (design §8: "ReleaseComposition (AC7) takes
    the leg and composed cases"), and, at step 6, the frozen-policy cases (the
    freeze carries the policy it froze under and says so).

    [2026-09-20, f015578a82ba: the walker and the freeze door were deleted with the
    old release path. `FrozenPolicyCases` (every case drove the freeze door) and
    `WalkerAdoptionCases` (every case drove the walker) left this class with their
    subjects; the walker's legs left the composed cases that stayed. "Walked by the
    real walker" above is history.]

    The cases live in `f1_s7_cases.ReleaseCompositionCases`,
    `f1_s5b_cases.LegsAndProduceKeyCases` and `f1_s13_cases.AdoptionCases`;
    this class gives them the name AC7's verify command selects. Nothing is
    authored here, for PreflightContract's reason.
    """


if __name__ == "__main__":
    unittest.main()
