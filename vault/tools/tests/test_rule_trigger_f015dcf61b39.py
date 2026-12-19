"""f015dcf61b39 (Agent Lifecycle v4 slice 1b): studio memory's current tier in rule-plus-trigger form.

This file holds the mechanism's classes, built by Talos: MembershipFrozen (AC4), OneRendererEveryWriter (AC5)
and RuleReadAsYaml (the reader's own contract, added at T106 after A208 found the regex reader keeping YAML
escapes); and the content classes, written at T106 once Argus's digest rewrite and rule lines and Metis's frozen
inventory and reviewed map existed: ObligationMapComplete (AC1), DigestShape (AC2), PinsKeepTheirWords (AC3).
They prove traceability and shape against frozen fixtures, never that a shortened line still means what the old
one did: that is AC7's cold reader.

Run:      PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_rule_trigger_f015dcf61b39.py <Class> -v
Controls: python3 -B vault/tools/tests/test_rule_trigger_f015dcf61b39.py --control <name>
          (the CONTROLS dict below is the list; run a bad name for the names). Each runs the positive first (126 if it
          fails), then its class under the named regression, and returns that run's failing status.
D1 (Metis G154, evt_18a966e2925916eb_00001986): RatifiedAdditionKept holds the tier to its one ratified
addition plus the frozen 45; MembershipFrozen and the skill-step test read the frozen 45 (frozen_input_studio).

f015093c1119: NO CHECK HERE READS THE LIVE STUDIO MEMORY. The tier index and the pin entries the tests read are a frozen copy in
fixtures/frozen_tier_f015093c1119/ (byte copies from git at 83d62608c, where this file last landed; sha256 per file in its
MANIFEST.json, asserted by FrozenTierBytes). Before, every pin Mike ratified changed the live files and turned eight of these tests
red, and each release capture had to triage them again. The one live read left is deliberate and named: the digest (DIGEST), which
is the thing AC1 and AC2 test, and the skill and the two curator copies (SKILL, CURATORS), which are the writers AC5 tests.
One more read, added by f01518e54ed1: the committed event stream named by a ratified addition's or an amendment's `review` id
(committed_event). Streams are append-only, so it cannot drift the way the live reads above could.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import yaml  # noqa: E402

from lib import governed_path, memory_surfaces  # noqa: E402
from lib import studio_memory_tier as smt  # noqa: E402

FIXTURES = TOOLS / "tests" / "fixtures"
MEMBERSHIP = FIXTURES / "tier_membership_f015dcf61b39.json"
# AC1 to AC3. The first three are Metis G150's frozen non-author work, copied byte for byte and pinned by hash;
# the map is her reviewer-corrected v6 (accepted 2026-10-05T04:33Z, evt_16948dd26a61cc45_00000069) over Argus's
# candidate lines v6 (v4 -> v5 -> v5.1 -> v6), re-pinned to v7 at the cutover: v7 changes D05.01 only, to the
# canonical Compact-Continue trigger (Metis G154, evt_18a966e2925916eb_00001981; her review appended to the map's,
# G150's kept; derived by agents/argus/.tropo-capsule/workspace/a216/cutover-port-plan/v7/build_candidate_v7.py);
# the bodies are derived from her frozen source baseline by
# workspace/t106/make_pin_bodies.py (agents/talos). Each fixture is a byte copy of a reviewed file and its sha256 is
# asserted below, so a drifted copy fails before any other assertion; none is generated from the digest or the
# entries under test.
INVENTORY = FIXTURES / "obligation_inventory_f015dcf61b39.json"
OBLIGATION_MAP = FIXTURES / "obligation_map_v7_reviewed_f015dcf61b39.json"
CANDIDATES = FIXTURES / "candidate_lines_v7_f015dcf61b39.json"
PIN_BODIES = FIXTURES / "pin_bodies_f015dcf61b39.json"
INVENTORY_SHA = "40b4f4ce85d08b43920f1efed0223833cc5b311125f77625b69cdb4a6e48bf37"
MAP_SHA = "09b584fc4950c3e6f4f4a720a12aedebc29fd548b2193b4f01a64ec44e18890a"
# D05.01 only was re-pinned on 2026-12-14 (T132, f0159d83b69e) to the wording Argus A224 gave the live digest at 3642584b77
# (f0156db766f2): the digest is read live, so that edit turned this file and test_rule_trigger_frozen_input red until the one
# line here moved with it. The fixture's `digest_sha256` is still the original candidate digest's: the reviewed map pins it.
CANDIDATES_SHA = "24613b07725b15f725bfd129cc6b2e4f17d28322e9427cec5e939309704f138d"
BASELINE_SHA = "37431501136e05663b3ba7538fd3288eb0fb8c9378e21b382524877e521045c3"
DIGEST = ROOT / ".tropo" / "boot-digest.md"
FROZEN_TIER = FIXTURES / "frozen_tier_f015093c1119"     # f015093c1119: the tier index and the entries it names, never the live ones
FROZEN_MANIFEST = FROZEN_TIER / "MANIFEST.json"
ENTRIES = FROZEN_TIER / "entries"
# Only a LOCATION, never read for content: the external row's link points at a vault record, and the at-need check resolves that link
# from the folder the live index sits in.
LIVE_MEMORY_DIR = ROOT / ".tropo-studio" / "memory"
DISPOSITIONS = {"retained", "retained-partial", "historical", "at-need", "discharged"}
MD_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
DIGEST_RULE = re.compile(r"^- \*\*[^*]+\*\*.* → .+")      # a rule line: a bold trigger, then the arrow
PIN_RULE = re.compile(r"^\*\*.+\*\* → ")
SKILL = ROOT / "vault" / "skills" / "tropo-memory-write.md"
CURATORS = (ROOT / "agents/sa/sa.memory-curator/sa.memory-curator.md", ROOT / "vault/session-agents/50c0bdce.md")
CLI = TOOLS / "tropo-memory-tier.py"
OLD_CURATOR_RULE = "as a curated pointer index of `tier: current` entries"

# f01518e54ed1 (Argus A228, evt_b51c083be28ac6fe_00004066, option 1). The digest and Metis's reviewed map were frozen with 69
# digest lines; the digest has been edited since, and each edit turned this file red until somebody moved a fixture by hand. What
# is ratified after the freeze is now NAMED here, exact, with the authority that ratified it and the event of the review. The
# reviewed 69 stay the reviewed 69. A digest line in neither place is a stranger; a second addition needs its own entry.
# `review` is the event id of the reviewer's answer; None means nobody has reviewed it, and a test below fails on None.
RATIFIED_DIGEST_ADDITIONS = (
    {
        "id": "R1",
        "line": "- **The recovery has attested** → post the check-in the tool drafts (`--check-in`, then `--check-in --next \"<action>\" --send`): you are back, your next actions, is anything waiting on you. Ordinary work goes on; nothing irreversible (retire, publish, delete or recycle, or push into another agent's work) until someone answers or 30 minutes after it goes out. An offer, a list of options or a summary that quotes one is not the principal's word to retire ([f0153bb9806c](../vault/files/compaction-recovery-a-compacted-agent-posts-its-next-f0153bb9806c.md), Mike 2026-10-24).",
        # The reviewed wording, pinned. Rewording the line now takes a hand on a third place (this hash) as well as the digest
        # and the line above, so it cannot happen by one edit; it does not stop a person who edits all three, which is why
        # the review event is checked too. A reworded line needs a fresh review and a new hash.
        "sha256": "6641f4c7516f003a34672e7460f3ece795d7c5c91c73e1da28334c0b27f0580e",
        "authority": "Mike, 2026-10-24 direction and 2026-10-25 yes to the wording (f0153bb9806c); landed by Argus A219 at c4d6488020 on 2026-11-27",
        "review": "evt_18a966e2925916eb_00002832",     # Metis G162: 'Ratified: the check-in line, on Mike's yes of 25 October, added at c4d6488020'
    },
)
# The reviewed map is frozen bytes (MAP_SHA). Where the digest changed ON PURPOSE and the map's account of one item is no longer
# true, the correction is laid over it here, named, instead of editing the reviewed file. D13's frozen trigger is "compacted or
# auto-compacted session OR FORGOTTEN BOOT COMPLETION"; A224 (3642584b77, f0156db766f2) removed the second half from D05.01 on purpose.
MAP_AMENDMENTS = (
    {
        "item_id": "D13",
        "disposition": "retained-partial",
        "missing": ["forgotten boot completion (the trigger 'or you no longer remember completing boot')"],
        "authority": "Argus A228, evt_b51c083be28ac6fe_00004066: D13 is partial against the frozen trigger; forgotten boot alone was deliberately removed. Reason: A224's 3642584b77 (f0156db766f2): the old trigger matched every brand-new agent, so the cut was deliberate",
        "review": "evt_18a966e2925916eb_00002832",     # Metis G162: 'D13 to retained-partial, missing forgotten boot completion: OK'
    },
)
EVENT_ID = re.compile(r"^evt_[0-9a-f]{16}_[0-9]+$")


def committed_event(event_uid) -> dict:
    """The committed event with this uid, or {} when there is none. A review is only a review if the event it names is
    there, came from the reviewer's source and is about THIS work: a well-formed id nobody sent passes a shape check, and
    any other event from the same reviewer passes a sender check. Event streams are append-only and committed, so this
    read is stable (unlike the live reads this file stopped making)."""
    if not isinstance(event_uid, str) or not EVENT_ID.match(event_uid):
        return {}
    path = ROOT / "vault" / "events" / "streams" / f"{event_uid.split('_')[1]}.jsonl"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if event_uid in line:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("event_uid") == event_uid:
                    return event
    return {}


def review_problem(entry: dict, work_uid: str) -> str:
    """'' when `entry['review']` names a committed event from Metis's source about `work_uid`, else why not."""
    event = committed_event(entry.get("review"))
    if not event:
        return f"{entry.get('review')!r} is not a committed event: nobody has reviewed this"
    if event.get("source") != "/agents/metis":
        return f"{entry['review']} was sent from {event.get('source')!r}, not by Metis"
    if (event.get("data") or {}).get("work") != work_uid:
        return f"{entry['review']} is about {(event.get('data') or {}).get('work')!r}, not about {work_uid}"
    return ""


def frozen_tier_absent_reason():
    """None when the frozen tier is in this tree, else why this file cannot run here. Argus A219's ruling on f015093c1119: the frozen
    tier is 45 full private pins, so the release box does not carry it (the ship manifest rules the folder DENY), and where it is
    absent these tests skip, by name, instead of erroring on a missing file."""
    if FROZEN_MANIFEST.is_file():
        return None
    return (f"the frozen studio-memory tier ({FROZEN_TIER.relative_to(ROOT).as_posix()}/) is not in this tree: it holds full private pins, "
            f"so the release box does not carry it; these tests run in the source Studio only")


def setUpModule():
    reason = frozen_tier_absent_reason()
    if reason:
        raise unittest.SkipTest(reason)


def tier_index() -> Path:
    """The tier index the tests read: the FROZEN copy (f015093c1119), never the live studio memory index."""
    return FROZEN_TIER / "memory-current.md"


def skill_text() -> str:
    return SKILL.read_text(encoding="utf-8")


def fixture_studio(tmp: Path, *, index_name: str = "memory-current.md") -> Path:
    """A Studio holding a copy of the frozen index and every entry its tier rows name."""
    root = tmp / "studio"
    entries = root / ".tropo-studio" / "memory" / "entries"
    entries.mkdir(parents=True)
    shutil.copy2(tier_index(), root / ".tropo-studio" / "memory" / index_name)
    for row in smt.parse(tier_index().read_text(encoding="utf-8")).rows:
        src = ENTRIES / f"{row.uid}.md"
        if row.kind == "entry" and src.is_file():
            shutil.copy2(src, entries / src.name)
    return root


_FROZEN_ROOT = None


def frozen_root() -> Path:
    """A Studio-shaped root holding the frozen tier and entries, for the helpers that take a Studio root (smt.render,
    smt.entry_rules, memory_surfaces.studio_index). They read `<root>/.tropo-studio/memory/...`, so passing ROOT would read the live
    files; this is built once per process in a temp folder and removed at exit."""
    global _FROZEN_ROOT
    if _FROZEN_ROOT is None:
        tmp = Path(tempfile.mkdtemp(prefix="frozen-tier-root-"))
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        _FROZEN_ROOT = fixture_studio(tmp)
    return _FROZEN_ROOT


# D1, AC4's "separate, ratified add" (Metis G154, evt_18a966e2925916eb_00001986; decision note
# agents/metis/.tropo-capsule/workspace/g154/cutover-membership-decision.md): the ONE row ratified after the frozen 45.
# metis-g152 added it on main in fb9aa0006 (2026-10-09), before the cutover port carried it; it keeps that exact text,
# that FIRST position and no rule (the renderer keeps its text and says why). Reviewed expected data, never read from
# the live tier; the frozen 45 stay in tier_membership_f015dcf61b39.json, unchanged.
RATIFIED_ADDITIONS = (
    {"target": "f015e803878a", "position": 1, "added_in": "fb9aa0006", "ratified": "evt_18a966e2925916eb_00001986",
     "text": "- 2026-10-09 · [Protect time and capacity](entries/f015e803878a.md) · feedback · Justify costly "
             "verification by user consequence and new evidence; keep reboot preparation bounded and give "
             "temporary environments a disposal point."},
)


def baseline_targets() -> list:
    return [r["target"] for r in json.loads(MEMBERSHIP.read_text(encoding="utf-8"))["rows"]]


def ratified_live_targets() -> list:
    """The tier's exact membership: the frozen 45 in baseline order, each ratified addition at its position."""
    targets = baseline_targets()
    for add in sorted(RATIFIED_ADDITIONS, key=lambda a: a["position"]):
        targets.insert(add["position"] - 1, add["target"])
    return targets


def tier_text() -> str:
    """The frozen tier index text. A control replaces this to move or add a row."""
    return tier_index().read_text(encoding="utf-8")


def frozen_input_studio(tmp: Path) -> Path:
    """fixture_studio with the ratified additions taken back out: the frozen 45-row input AC4's and AC5's mechanism
    tests were written against. Each addition must sit exactly once at its ratified position with its exact text, or
    this refuses; nothing else is removed."""
    root = fixture_studio(tmp)
    index = memory_surfaces.studio_index(root)
    tier = smt.parse(index.read_text(encoding="utf-8"))
    for add in sorted(RATIFIED_ADDITIONS, key=lambda a: a["position"], reverse=True):
        at = add["position"] - 1
        assert [r.text for r in tier.rows].count(add["text"]) == 1 and tier.rows[at].text == add["text"], \
            f"ratified row {add['target']} is not once at position {add['position']} with its exact text"
        del tier.rows[at], tier.seps[at]
    index.write_text(tier.before + "".join(r.text + s for r, s in zip(tier.rows, tier.seps)) + tier.after,
                     encoding="utf-8")
    return root


def cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(CLI), "--root", str(root), *args],
                          capture_output=True, text=True, timeout=120)


def follow_the_skill_studio_step(root: Path, uid: str, rule: str, text: str) -> None:
    """Do what the memory-write skill's studio-scope step says, as an agent following it would:
    run the command it names, or, where it names none, hand-append the row format it shows."""
    entry = root / ".tropo-studio" / "memory" / "entries" / f"{uid}.md"
    entry.write_text(f"---\nuid: {uid}\ntitle: A pin written through the skill\nrule: \"{rule}\"\n---\nbody\n",
                     encoding="utf-8")
    if "tropo-memory-tier.py add <uid>" in text:
        done = cli(root, "add", uid)
        assert done.returncode == 0, done.stdout + done.stderr
        return
    index = memory_surfaces.studio_index(root)
    parsed = smt.parse(index.read_text(encoding="utf-8"))
    parsed.seps.append(parsed.seps[-1]); parsed.seps[-2] = "\n\n"
    parsed.rows.append(smt.Row(text=f'- 2026-10-05 · [{uid}](entries/{uid}.md) · feedback · "{rule}"'))
    index.write_text(parsed.before + "".join(r.text + s for r, s in zip(parsed.rows, parsed.seps)) + parsed.after,
                     encoding="utf-8")


def rebuild_from_tier_current(root: Path, text: str):
    """The curator's pre-slice contract, kept here as the AC4 control's regression: rebuild the tier
    from the entries whose front matter says `tier: current`."""
    parsed = smt.parse(text)
    keep = []
    for row in parsed.rows:
        entry = Path(root) / ".tropo-studio" / "memory" / "entries" / f"{row.uid}.md"
        head = entry.read_text(encoding="utf-8").split("\n---\n", 1)[0] if entry.is_file() else ""
        if re.search(r"^tier:\s*current\s*$", head, re.M):
            keep.append(row)
    body = "\n\n".join(r.text for r in keep) + "\n\n"
    return parsed.before + body + parsed.after, []


def with_rule(text: str, rule_yaml: str) -> str:
    """The entry's text with its front matter's `rule:` replaced by `rule_yaml`, the YAML after the key
    (` "one rule"` or a block of `\\n  - "a"` lines). The old rule goes first: the live entries carry one,
    and YAML keeps the last of two equal keys, so a second `rule:` written above it would silently lose."""
    head, fence, rest = text.partition("\n---\n")
    kept, skipping = [], False
    for line in head.split("\n"):
        if line.startswith("rule:"):
            skipping = True
            continue
        if skipping and (line.startswith("  ") or line.startswith("- ")):
            continue
        skipping = False
        kept.append(line)
    out = "\n".join(kept) + "\nrule:" + rule_yaml + fence + rest
    assert len(re.findall(r"^rule:", out.partition("\n---\n")[0], re.M)) == 1, "the fixture must hold exactly one rule: key"
    return out


def regex_entry_rules(root: Path, uid: str):
    """The reader before the cure, kept as the control's regression: a regex finds `rule:` and strips the
    outer quotes, so the backslash of every YAML escape stays in the text."""
    text = (Path(root) / ".tropo-studio" / "memory" / "entries" / f"{uid}.md").read_text(encoding="utf-8")
    front = text[4:].split("\n---\n", 1)[0]
    m = re.search(r"^rule:[ \t]*(.*)$", front, re.M)
    if not m:
        return None, f"entry {uid} has no rule"
    value = m.group(1).strip()
    if value:
        rules = [value.strip("'\"")]
    else:
        rules = []
        for ln in front[m.end():].splitlines()[1:]:
            if not ln.startswith(("  -", "- ")):
                break
            rules.append(ln.split("-", 1)[1].strip().strip("'\""))
    if not rules or len(rules) > smt.RULE_MAX or any(not r or len(r) > smt.RULE_CHARS for r in rules):
        return None, f"entry {uid} has a rule outside the shape"
    return rules, ""


class FrozenTierBytes(unittest.TestCase):
    """f015093c1119: the frozen tier is the bytes its manifest names (a hand edit of a fixture fails here before any other
    assertion), the files on disk are exactly the files it lists, and an entry row never lacks its frozen entry (which is what
    would send a reader looking for the live one)."""

    def test_every_file_is_the_bytes_the_manifest_names_and_there_are_no_others(self):
        manifest = json.loads(FROZEN_MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual("f015093c1119", manifest["task"])
        self.assertEqual(len(smt.parse(tier_text()).rows), manifest["rows"])
        on_disk = {p.relative_to(FROZEN_TIER).as_posix() for p in FROZEN_TIER.rglob("*") if p.is_file()} - {"MANIFEST.json"}
        self.assertEqual(sorted(manifest["files"]), sorted(on_disk))
        wrong = [rel for rel, sha in manifest["files"].items() if sha256_file(FROZEN_TIER / rel) != sha]
        self.assertEqual([], wrong, "frozen files that are no longer the frozen bytes")

    def test_every_entry_row_has_its_frozen_entry(self):
        absent = [r.uid for r in smt.parse(tier_text()).rows if r.kind == "entry" and not (ENTRIES / f"{r.uid}.md").is_file()]
        self.assertEqual([], absent)


class MembershipFrozen(unittest.TestCase):
    """AC4: the rendered tier has exactly the 45 baseline rows, in order; rendering never changes membership.
    The input is the frozen 45 (frozen_input_studio); the live tier's one ratified addition is RatifiedAdditionKept's."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tier-membership-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_rendered_tier_is_the_45_baseline_rows_in_order(self):
        baseline = json.loads(MEMBERSHIP.read_text(encoding="utf-8"))
        self.assertEqual(45, len(baseline["rows"]))
        root = frozen_input_studio(self.tmp)
        rendered, _warnings = smt.render(root, memory_surfaces.studio_index(root).read_text(encoding="utf-8"))
        self.assertEqual([r["target"] for r in baseline["rows"]], [r.uid for r in smt.parse(rendered).rows])

    def test_rows_without_a_rule_keep_their_text_and_say_why(self):
        text = tier_index().read_text(encoding="utf-8")
        rendered, warnings = smt.render(frozen_root(), text)
        no_rule = [r for r in smt.parse(text).rows if r.kind != "entry" or not smt.entry_rules(frozen_root(), r.uid)[0]]
        self.assertEqual(len(no_rule), len(warnings))
        for row in no_rule:
            self.assertIn(row.text, rendered)
        external = [w for w in warnings if "external" in w]
        self.assertEqual(["row f0158b5e17e0: an external target keeps its text"], external)

    def test_a_rule_renders_its_row_and_rendering_is_byte_stable(self):
        root = frozen_input_studio(self.tmp)
        first = smt.parse(memory_surfaces.studio_index(root).read_text(encoding="utf-8")).rows[0]
        entry = root / ".tropo-studio" / "memory" / "entries" / f"{first.uid}.md"
        entry.write_text(with_rule(entry.read_text(encoding="utf-8"),
                                   "\n  - \"**You ship records out** → hold back private ones.\""
                                   "\n  - \"**You import a file** → mark it private.\""), encoding="utf-8")
        self.assertEqual(0, cli(root, "render").returncode)
        once = memory_surfaces.studio_index(root).read_text(encoding="utf-8")
        row = smt.parse(once).rows[0]
        self.assertEqual("- **You ship records out** → hold back private ones. · " + first.link
                         + "\n  - **You import a file** → mark it private.", row.text)
        self.assertEqual(45, len(smt.parse(once).rows))
        self.assertEqual(0, cli(root, "check").returncode)
        self.assertEqual(0, cli(root, "render").returncode)
        self.assertEqual(once, memory_surfaces.studio_index(root).read_text(encoding="utf-8"))


class RatifiedAdditionKept(unittest.TestCase):
    """D1, AC4's separate ratified add: the FROZEN tier (f015093c1119: the live tier is no longer read here) is exactly 46 rows,
    f015e803878a first, then the frozen 45 in baseline order. Exact list equality rejects an extra row, a duplicate, a dropped row
    and any reorder. The added row keeps its exact text and no rule, says why, and rendering the tier is byte-stable. Holding the
    LIVE tier to this membership is not this file's job any more: a ratified pin changes the live files by design."""

    def test_the_frozen_tier_is_the_ratified_addition_then_the_45_baseline_rows(self):
        want = ratified_live_targets()
        self.assertEqual(46, len(want))
        self.assertEqual(len(want), len(set(want)), "the expected membership repeats a target")
        self.assertEqual(want[1:], baseline_targets())
        rows = smt.parse(tier_text()).rows
        self.assertEqual(want, [r.uid for r in rows])
        for add in RATIFIED_ADDITIONS:
            self.assertEqual(add["text"], rows[add["position"] - 1].text)

    def test_the_ratified_row_keeps_its_text_says_why_and_renders_byte_stable(self):
        text = tier_text()
        rendered, warnings = smt.render(frozen_root(), text)
        self.assertEqual(text, rendered)
        for add in RATIFIED_ADDITIONS:
            self.assertEqual((None, f"entry {add['target']} has no rule"), smt.entry_rules(frozen_root(), add["target"]))
            self.assertIn(f"row {add['target']}: entry {add['target']} has no rule; it keeps its text", warnings)


class OneRendererEveryWriter(unittest.TestCase):
    """AC5: the skill, both curator copies and the validator all go through the one renderer."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tier-writers-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_skills_studio_step_adds_a_row_rendered_from_its_rule(self):
        root = frozen_input_studio(self.tmp)
        rule = "**You test the writers** → the row comes from this rule."
        follow_the_skill_studio_step(root, "f015aaaaaaa1", rule, skill_text())
        rows = smt.parse(memory_surfaces.studio_index(root).read_text(encoding="utf-8")).rows
        self.assertEqual(46, len(rows))
        self.assertTrue(rows[-1].text.startswith("- " + rule + " · ["), rows[-1].text)
        self.assertEqual(0, cli(root, "check").returncode, "the skill's row is not the renderer's")

    def test_both_curator_copies_render_and_neither_rebuilds_from_tier_current(self):
        root = fixture_studio(self.tmp)
        before = [r.uid for r in smt.parse(memory_surfaces.studio_index(root).read_text(encoding="utf-8")).rows]
        for copy in CURATORS:
            with self.subTest(copy=copy.relative_to(ROOT).as_posix()):
                text = copy.read_text(encoding="utf-8")
                self.assertIn("tropo-memory-tier.py render", text)
                self.assertNotIn(OLD_CURATOR_RULE, text)
                self.assertEqual(0, cli(root, "render").returncode)
                after = smt.parse(memory_surfaces.studio_index(root).read_text(encoding="utf-8")).rows
                self.assertEqual(before, [r.uid for r in after])

    def test_a_hand_edit_turns_the_validator_check_to_warn(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("validate_for_tier", str(TOOLS / "tropo-validate.py"))
        validate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validate)
        root = fixture_studio(self.tmp)
        root_entries = root / ".tropo-studio" / "memory" / "entries"
        first = smt.parse(memory_surfaces.studio_index(root).read_text(encoding="utf-8")).rows[0]
        entry = root_entries / f"{first.uid}.md"
        entry.write_text(with_rule(entry.read_text(encoding="utf-8"),
                                   " \"**You hand-edit a row** → the validator warns.\""), encoding="utf-8")
        self.assertEqual(0, cli(root, "render").returncode)
        self.assertEqual(0, validate.check_studio_memory_tier(root)[1])
        index = memory_surfaces.studio_index(root)
        index.write_text(index.read_text(encoding="utf-8").replace("the validator warns", "nobody notices"),
                         encoding="utf-8")
        findings, warnings = validate.check_studio_memory_tier(root)
        self.assertEqual(1, warnings)
        self.assertIn(first.uid, findings[0])

    def test_the_index_is_found_through_studio_index_after_the_rename(self):
        root = fixture_studio(self.tmp, index_name="memory.md")
        self.assertEqual("memory.md", memory_surfaces.studio_index(root).name)
        self.assertEqual(0, cli(root, "check").returncode)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def new_digest() -> str:
    """The digest the slice lands. A control replaces this to take one mapped line out of it."""
    return DIGEST.read_text(encoding="utf-8")


def entry_text(uid: str) -> str:
    """A studio memory entry as it lies on disk. A control replaces this to edit one body."""
    return (ENTRIES / f"{uid}.md").read_text(encoding="utf-8")


def digest_body(text: str) -> str:
    split = governed_path.split_frontmatter(text)
    return split.rest if split else text


def entry_rule_lines(uid: str):
    """An entry's rule lines read by plain PyYAML, not by the renderer under test: [line, ...] or None."""
    split = governed_path.split_frontmatter(entry_text(uid))
    rule = (yaml.safe_load(split.body) or {}).get("rule") if split else None
    if rule is None:
        return None
    return [r.strip() for r in ([rule] if isinstance(rule, str) else rule)]


def amended_map(raw: dict) -> dict:
    """The reviewed map with MAP_AMENDMENTS laid over it: a copy, so the reviewed bytes are never changed. An amendment
    names an item the map holds and changes only its disposition and what it lost."""
    out = json.loads(json.dumps(raw))
    by_item = {m["item_id"]: m for m in out["mappings"]}
    for a in MAP_AMENDMENTS:
        assert a["item_id"] in by_item, f"amendment names {a['item_id']}, which the reviewed map does not hold"
        by_item[a["item_id"]]["disposition"] = a["disposition"]
        by_item[a["item_id"]]["missing"] = list(a["missing"])
    return out


def line_is_in_the_new_content(line: dict, inventory: dict, digest: str) -> str:
    """'' when a candidate line is present in what the slice lands, else why it is not. A digest line is a whole
    line of the digest; a pin line is the nth `rule:` line of the entry behind that tier row; `orig` is a row the
    renderer leaves as it is (the external task row), whose text is in the index."""
    if line["id"].startswith("D"):
        return "" if line["text"].strip() in {ln.rstrip() for ln in digest.splitlines()} else "not a line of the new digest"
    pin_id, tail = line["id"].split(".", 1)
    member = next((m for m in inventory["membership"] if m["pin_id"] == pin_id), None)
    if member is None:
        return f"no tier row {pin_id}"
    if tail == "orig":
        index = tier_index().read_text(encoding="utf-8")
        return "" if line["text"].strip() in index else "the unchanged row is not in the studio memory index"
    rules = entry_rule_lines(member["uid"])
    if not rules or int(tail) > len(rules):
        return f"entry {member['uid']} has no rule {tail}"
    return "" if rules[int(tail) - 1] == line["text"].strip() else f"entry {member['uid']} rule {tail} is not the candidate's"


class ObligationMapComplete(unittest.TestCase):
    """AC1: every old obligation is accounted for. Metis's frozen inventory (217 items from the old digest and the
    45 rows' sources, authored by a non-author before the rewrite was reviewed) is mapped by her reviewer-corrected
    v4 map to Argus's candidate lines, and every mapped line is present in what the slice lands: a digest line is
    a whole line of the digest, a pin line is the entry's own `rule:` line. This proves traceability, not that a
    shortened line still means what the old one did: that is AC7's cold reader."""

    @classmethod
    def setUpClass(cls):
        cls.inventory = load(INVENTORY)
        cls.raw_mapping = load(OBLIGATION_MAP)           # Metis's reviewed bytes, as accepted
        cls.mapping = amended_map(cls.raw_mapping)       # with the named amendments laid over (MAP_AMENDMENTS)
        cls.candidates = load(CANDIDATES)
        cls.lines = {ln["id"]: ln for ln in cls.candidates["lines"]}
        cls.digest = new_digest()

    def test_the_fixtures_are_the_frozen_bytes_and_the_reviewers_are_named(self):
        self.assertEqual(INVENTORY_SHA, sha256_file(INVENTORY))
        self.assertEqual(MAP_SHA, sha256_file(OBLIGATION_MAP))
        self.assertEqual(CANDIDATES_SHA, sha256_file(CANDIDATES))
        self.assertEqual("metis-g150", self.inventory["frozen_by"])
        self.assertEqual("metis-g150", self.mapping["review"]["by"])
        self.assertEqual(INVENTORY_SHA, self.mapping["inventory_sha256"])
        self.assertEqual(self.mapping["candidate_digest_sha256"], self.candidates["digest_sha256"])

    def test_every_inventory_item_has_exactly_one_mapping(self):
        items = [i["id"] for i in self.inventory["items"]]
        mapped = [m["item_id"] for m in self.mapping["mappings"]]
        self.assertEqual(217, len(items))
        self.assertEqual(len(items), len(set(items)), "the inventory repeats an item id")
        self.assertEqual(sorted(items), sorted(mapped), "an item with no mapping, or a mapping for no item")

    def test_every_mapping_lands_on_lines_that_are_in_the_new_content(self):
        failures = []
        for m in self.mapping["mappings"]:
            item = m["item_id"]
            if m["disposition"] not in DISPOSITIONS:
                failures.append(f"{item}: disposition {m['disposition']!r} is not one of {sorted(DISPOSITIONS)}")
            if not m["maps_to"]:
                failures.append(f"{item}: maps to no line")
            for lid in m["maps_to"]:
                line = self.lines.get(lid)
                if line is None:
                    failures.append(f"{item}: line {lid} is not a candidate line")
                    continue
                why = line_is_in_the_new_content(line, self.inventory, self.digest)
                if why:
                    failures.append(f"{item}: line {lid}: {why}")
        self.assertEqual([], failures)

    def test_an_at_need_item_points_at_the_full_text(self):
        """Where does the full text live? For a digest line or an unchanged row, in a source its own text
        links; for a pin's rule line, in the entry its tier row links (the renderer writes that link)."""
        index = tier_index().read_text(encoding="utf-8")
        at_need = [m for m in self.mapping["mappings"] if m["disposition"] == "at-need"]
        self.assertTrue(at_need, "the census read no at-need item")
        for m in at_need:
            with self.subTest(item=m["item_id"]):
                linked = False
                for lid in m["maps_to"]:
                    if lid.startswith("D") or lid.endswith(".orig"):
                        home = DIGEST.parent if lid.startswith("D") else LIVE_MEMORY_DIR
                        linked |= any((home / t.split("#")[0]).resolve().is_file()
                                      for t in MD_LINK.findall(self.lines[lid]["text"]))
                    else:
                        uid = next(mm["uid"] for mm in self.inventory["membership"] if mm["pin_id"] == lid.split(".")[0])
                        linked |= (ENTRIES / f"{uid}.md").is_file() and f"entries/{uid}.md" in index
                self.assertTrue(linked, f"{m['item_id']}: no mapped line leads to its full text")

    def test_d13_is_partial_against_its_frozen_trigger_and_the_amendment_is_reviewed(self):
        """f01518e54ed1: D13's frozen trigger is 'Compacted/auto-compacted session or forgotten boot completion'. The
        digest line it maps to no longer says the second half (A224 removed it on purpose), so the map must not call D13
        fully retained. The loss is named; the amendment carries its authority and the event id of the review."""
        item = next(i for i in self.inventory["items"] if i["id"] == "D13")
        self.assertIn("forgotten boot", item["trigger"], "D13's frozen trigger no longer names forgotten boot: the amendment is moot")
        d13 = next(m for m in self.mapping["mappings"] if m["item_id"] == "D13")
        self.assertEqual("retained-partial", d13["disposition"])
        self.assertTrue(any("forgotten boot" in lost for lost in d13["missing"]))
        # the LIVE digest line D13 maps to, not the candidate fixture's copy of it (they are equal today, but only the digest can drift)
        live = [ln for ln in self.digest.splitlines() if ln.startswith("- **Compaction or forgotten boot**")]
        self.assertEqual(1, len(live), "the digest holds no single line D13 maps to")
        self.assertNotIn("no longer remember completing boot", live[0], "the digest line says forgotten boot again: drop the amendment")
        self.assertEqual(1, len(MAP_AMENDMENTS))
        for a in MAP_AMENDMENTS:
            with self.subTest(amendment=a["item_id"]):
                self.assertTrue(a["authority"].strip(), "no authority named")
                self.assertRegex(a["review"] or "", EVENT_ID, "the review event id is missing: nobody has reviewed this amendment")
                self.assertEqual("", review_problem(a, "f01518e54ed1"), "this amendment has no review")

    def test_a_partly_retained_item_says_what_it_lost_and_nothing_else_does(self):
        for m in self.mapping["mappings"]:
            with self.subTest(item=m["item_id"]):
                self.assertEqual(m["disposition"] == "retained-partial", bool(m["missing"]),
                                 f"{m['item_id']}: {m['disposition']} with missing={m['missing']!r}")

    def test_the_counts_the_reviewed_files_declare(self):
        """Expected values are the REVIEWED files' own (A209's refresh rule 1 and 4), written as literals with
        the reason, never counted from the digest or the entries under test. Candidate lines v6: 161 = 69 digest
        lines (D) + 92 pin lines (P; one of them, P03.orig, is the external task row that is not an entry rule, so
        91 rule lines, which grew with v3: 89, v3.1: 90, v3.2: 91, as Metis's rounds added P01.2 on f0154869c23e,
        P30.1 reworded and P30.2 added on f01591218f07, and D11.08 after D11.07). The reviewed map: 217 items,
        accepted by Metis 2026-10-05 (168 retained, 9 retained-partial, 22 historical, 17 at-need, 1 discharged)."""
        from collections import Counter
        ids = [ln["id"] for ln in self.candidates["lines"]]
        self.assertEqual((161, 69, 92, 1), (len(ids), sum(i.startswith("D") for i in ids),
                                            sum(i.startswith("P") for i in ids),
                                            sum(i.endswith(".orig") for i in ids)))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({"retained": 168, "retained-partial": 9, "historical": 22, "at-need": 17, "discharged": 1},
                         dict(Counter(m["disposition"] for m in self.raw_mapping["mappings"])))
        # f01518e54ed1: with the one named amendment (D13, retained to retained-partial) laid over the reviewed counts
        self.assertEqual({"retained": 167, "retained-partial": 10, "historical": 22, "at-need": 17, "discharged": 1},
                         dict(Counter(m["disposition"] for m in self.mapping["mappings"])))
        self.assertEqual(217, len(self.mapping["mappings"]))
        for key in ("P01.2", "P30.1", "P30.2", "D11.08"):
            self.assertIn(key, ids, f"{key} is a v5.1/v6 addition the reviewed lines carry")


class DigestShape(unittest.TestCase):
    """AC2: every rule line of the digest has the shape '**trigger** → rule', every section links its full source,
    and the digest's size is reported (aspirational: under 8 KB; reported, never a reason to drop an inventory
    item)."""

    def test_every_rule_line_has_the_trigger_arrow_shape(self):
        bullets = [ln for ln in digest_body(new_digest()).splitlines() if ln.startswith("- ")]
        self.assertGreater(len(bullets), 40, "the census read too few rule lines to mean anything")
        self.assertEqual([], [ln[:90] for ln in bullets if not DIGEST_RULE.match(ln)])

    def test_every_section_links_its_full_source(self):
        headings = [ln for ln in digest_body(new_digest()).splitlines() if ln.startswith("## ")]
        self.assertGreater(len(headings), 8)
        for heading in headings:
            with self.subTest(section=heading[:60]):
                targets = MD_LINK.findall(heading)
                self.assertTrue(targets, "the section links no source")
                for target in targets:
                    self.assertTrue((DIGEST.parent / target.split("#")[0]).resolve().exists(), f"dead link {target}")

    def test_every_prose_line_is_a_candidate_line_and_the_rest_is_structure(self):
        """Nothing is added to the digest unmapped: each non-blank line of its body is one of the reviewed 69
        digest lines, or structure (the title, a section heading, a rule). Fixture-side: the 69 lines."""
        fixture = {ln["text"].strip() for ln in load(CANDIDATES)["lines"] if ln["id"].startswith("D")}
        ratified = {a["line"].strip() for a in RATIFIED_DIGEST_ADDITIONS}
        body = [ln.strip() for ln in digest_body(new_digest()).split("\n") if ln.strip()]
        strangers = [ln[:90] for ln in body if ln not in fixture and ln not in ratified and not ln.startswith("#") and ln != "---"]
        self.assertEqual([], strangers, "digest lines neither the reviewed candidate nor a named ratified addition holds")
        self.assertEqual(set(), fixture - set(body), "reviewed digest lines missing from the digest")
        self.assertEqual(set(), ratified - set(body), "a ratified addition is missing from the digest")
        for line in ratified | fixture:
            self.assertEqual(1, body.count(line), f"a digest line appears more than once: {line[:70]}")
        self.assertEqual(69, len(fixture))

    def test_a_ratified_addition_is_named_exact_and_reviewed(self):
        """f01518e54ed1: an addition that holds up this file's check is a record, not a loophole. Each carries an id, the
        exact line, the authority that ratified it and the event id of the review; there is exactly one today (a second
        moves this number with its own entry); and none repeats a reviewed line or breaks the rule shape."""
        reviewed = {ln["text"].strip() for ln in load(CANDIDATES)["lines"] if ln["id"].startswith("D")}
        ids = [a["id"] for a in RATIFIED_DIGEST_ADDITIONS]
        self.assertEqual(1, len(RATIFIED_DIGEST_ADDITIONS))
        self.assertEqual(len(ids), len(set(ids)))
        for a in RATIFIED_DIGEST_ADDITIONS:
            with self.subTest(addition=a["id"]):
                self.assertTrue(a["authority"].strip(), "no authority named")
                self.assertRegex(a["review"] or "", EVENT_ID, "the review event id is missing: nobody has reviewed this line")
                self.assertEqual("", review_problem(a, "f01518e54ed1"), "this line has no review")
                self.assertEqual(a["sha256"], hashlib.sha256(a["line"].encode("utf-8")).hexdigest(),
                                 "the line no longer matches the wording that was reviewed: it needs a fresh review and a new hash")
                self.assertRegex(a["line"], DIGEST_RULE)
                self.assertNotIn(a["line"].strip(), reviewed)

    def test_the_size_is_reported(self):
        size = len(digest_body(new_digest()).encode("utf-8"))
        sys.stderr.write(f"\ndigest body: {size} bytes (old body 19,358; aspirational bound 8,192; reported, not gated)\n")
        self.assertGreater(size, 0)


class PinsKeepTheirWords(unittest.TestCase):
    """AC3: every entry behind a current-tier row carries a `rule:` of one line, or up to three when the pin holds
    rules for different moments, each its own trigger and 280 characters at most; and every entry body is
    byte-identical to Metis's frozen baseline. (That Argus drafted the lines and the pin's author or Metis
    reviewed them is a review record, not something a test can read.)"""

    @classmethod
    def setUpClass(cls):
        cls.members = [m for m in load(INVENTORY)["membership"] if m["kind"] == "entry"]

    def test_every_tier_entry_carries_a_bounded_rule_of_its_own_triggers(self):
        self.assertEqual(44, len(self.members), "the census read a different number of entry rows")
        failures = []
        for m in self.members:
            rules = entry_rule_lines(m["uid"])
            if not rules:
                failures.append(f"{m['uid']}: no rule")
            elif not 1 <= len(rules) <= 3:
                failures.append(f"{m['uid']}: {len(rules)} rule lines")
            else:
                failures += [f"{m['uid']}: line {n}: {why}" for n, r in enumerate(rules, 1)
                             for why in (["over 280 characters"] if len(r) > 280 else []) +
                             ([] if PIN_RULE.match(r) else ["not '**trigger** → rule'"])]
        self.assertEqual([], failures)

    def test_each_entry_holds_exactly_the_reviewed_rule_lines_for_its_pin(self):
        """The reviewed candidate lines name, per pin, the rule lines its entry carries (P<pin>.<n>): the entry
        holds those lines, in that order, and no others. 91 rule lines across 44 entries (1 line: 12 entries,
        2: 17, 3: 15). Expected values come from the reviewed fixture; the entries are read by plain PyYAML."""
        from collections import Counter
        inventory = load(INVENTORY)
        by_pin = {}
        for ln in load(CANDIDATES)["lines"]:
            if ln["id"].startswith("P") and not ln["id"].endswith(".orig"):
                pin, n = ln["id"].split(".")
                by_pin.setdefault(pin, {})[int(n)] = ln["text"].strip()
        want = {}
        for m in inventory["membership"]:
            if m["kind"] == "entry":
                numbered = by_pin[m["pin_id"]]
                self.assertEqual(list(range(1, len(numbered) + 1)), sorted(numbered), f"{m['pin_id']}: a gap in the lines")
                want[m["uid"]] = [numbered[k] for k in sorted(numbered)]
        self.assertEqual((44, 91, {1: 12, 2: 17, 3: 15}),
                         (len(want), sum(map(len, want.values())), dict(Counter(map(len, want.values())))))
        drift = {uid: (entry_rule_lines(uid), lines) for uid, lines in want.items() if entry_rule_lines(uid) != lines}
        self.assertEqual({}, {uid: [d[0], d[1]] for uid, d in drift.items()}, "entries whose rule lines are not the reviewed ones")

    def test_every_entry_body_is_byte_identical_to_the_frozen_baseline(self):
        fixture = load(PIN_BODIES)
        self.assertEqual(BASELINE_SHA, fixture["source_baseline_sha256"])
        self.assertEqual(sorted(m["uid"] for m in self.members), sorted(fixture["bodies"]))
        changed = []
        for uid, want in fixture["bodies"].items():
            split = governed_path.split_frontmatter(entry_text(uid))
            body = split.rest if split else entry_text(uid)
            if hashlib.sha256(body.encode("utf-8")).hexdigest() != want:
                changed.append(uid)
        self.assertEqual([], changed, "entry bodies that are no longer the frozen text")


def quoted(text: str) -> str:
    """How an author writes a rule or title that holds quotes: a YAML double-quoted scalar, each `"` as `\\"`
    and each backslash doubled. json.dumps writes exactly that."""
    return json.dumps(text, ensure_ascii=False)


class RuleReadAsYaml(unittest.TestCase):
    """A rule is the string its YAML says it is (A208, on the first content landing: eight rows showed a
    literal backslash-quote and one 279-character rule was refused as 281). An escaped quote is one character,
    an apostrophe needs no doubling, a real backslash survives, and the 280-character shape counts the parsed
    text. The title a new row's link carries is read the same way."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tier-yaml-"))
        self.root = fixture_studio(self.tmp)
        self.first = smt.parse(memory_surfaces.studio_index(self.root).read_text(encoding="utf-8")).rows[0]
        self.entry = self.root / ".tropo-studio" / "memory" / "entries" / f"{self.first.uid}.md"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_rules(self, *rules: str) -> None:
        block = "".join("\n  - " + quoted(r) for r in rules)
        self.entry.write_text(with_rule(self.entry.read_text(encoding="utf-8"), block), encoding="utf-8")

    def rules(self):
        return smt.entry_rules(self.root, self.first.uid)

    def test_a_double_quote_and_an_apostrophe_render_verbatim(self):
        rule = 'You say "done" and it\'s the author\'s word → show the receipt.'
        self.write_rules(rule)
        self.assertEqual(([rule], ""), self.rules())
        self.assertEqual(0, cli(self.root, "render").returncode)
        row = smt.parse(memory_surfaces.studio_index(self.root).read_text(encoding="utf-8")).rows[0]
        self.assertEqual(f"- {rule} · {self.first.link}", row.text)
        self.assertNotIn("\\", row.text)

    def test_a_real_backslash_survives_as_one(self):
        rule = "**A path like C:\\tmp** → keep it as written."
        self.write_rules(rule)
        self.assertEqual(([rule], ""), self.rules())

    def test_the_shape_counts_the_parsed_rule_not_its_spelling(self):
        quoted_rule = '"' + "x" * 277 + '"'          # the shape A208 hit: 279 real characters, 281 as written
        self.assertEqual((279, 281), (len(quoted_rule), len(quoted(quoted_rule)) - 2))
        self.write_rules(quoted_rule)
        rules, why = self.rules()
        self.assertEqual([quoted_rule], rules, why)
        for length, fits in ((280, True), (281, False)):          # and the edge itself, both sides
            self.write_rules("y" * length)
            self.assertEqual(fits, self.rules()[0] is not None, f"{length} characters")

    def test_up_to_three_lines_each_read_verbatim_and_a_fourth_is_outside_the_shape(self):
        lines = ['**A "one"** → a.', "**It's two** → b.", '**Three "and" it\'s** → c.']
        self.write_rules(*lines)
        self.assertEqual((lines, ""), self.rules())
        self.write_rules(*lines, "**Four** → d.")
        rules, why = self.rules()
        self.assertIsNone(rules)
        self.assertIn("outside the shape", why)

    def test_front_matter_that_does_not_parse_keeps_its_row_and_says_how_to_write_the_rule(self):
        # What an author wrote who followed the skill's old line: the shape bare. It opens with `*`, a YAML alias.
        self.entry.write_text(with_rule(self.entry.read_text(encoding="utf-8"),
                                        " **You write it bare** → it does not parse."), encoding="utf-8")
        rules, why = self.rules()
        self.assertIsNone(rules)
        self.assertIn("does not parse as YAML", why)
        self.assertIn("double-quoted", why)
        index = memory_surfaces.studio_index(self.root)
        before = index.read_text(encoding="utf-8")
        done = cli(self.root, "render")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("does not parse as YAML", done.stdout, "the render says why the row kept its text")
        self.assertEqual(before, index.read_text(encoding="utf-8"), "an unreadable rule rewrites nothing")

    def test_a_title_with_an_escaped_quote_is_the_title_on_a_new_rows_link(self):
        uid, title = "f015aaaaaaa2", 'The "quoted" title'
        entry = self.root / ".tropo-studio" / "memory" / "entries" / f"{uid}.md"
        entry.write_text(f"---\nuid: {uid}\ntitle: {quoted(title)}\nrule: {quoted('**You add it** → it renders.')}\n---\nbody\n",
                         encoding="utf-8")
        self.assertEqual(title, smt.entry_title(self.root, uid))
        done = cli(self.root, "add", uid)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        rows = smt.parse(memory_surfaces.studio_index(self.root).read_text(encoding="utf-8")).rows
        self.assertEqual(f"[{title}](entries/{uid}.md)", rows[-1].link)

    def test_every_frozen_tier_rule_renders_as_an_independent_parse_reads_it(self):
        """The frozen population (f015093c1119: it was the live one), parsed by plain PyYAML and not by the loader the product uses."""
        import yaml
        text = tier_index().read_text(encoding="utf-8")
        rendered, _warnings = smt.render(frozen_root(), text)
        read = 0
        for row in smt.parse(rendered).rows:
            if row.kind != "entry":
                continue
            head = (ENTRIES / f"{row.uid}.md").read_text(encoding="utf-8")[4:].split("\n---\n", 1)[0]
            rule = yaml.safe_load(head).get("rule")
            if rule is None:
                continue
            want = [r.strip() for r in ([rule] if isinstance(rule, str) else rule)]
            self.assertEqual(f"- {want[0]} · {row.link}" + "".join("\n  - " + r for r in want[1:]), row.text, row.uid)
            read += 1
        self.assertGreater(read, 0, "the census read no rule")


def _digest_without_a_mapped_line() -> str:
    """AC1's control: a copy of the new digest with ONE line the map points at taken out."""
    lines = {ln["id"]: ln for ln in load(CANDIDATES)["lines"]}
    gone = lines[next(lid for m in load(OBLIGATION_MAP)["mappings"] for lid in m["maps_to"] if lid.startswith("D"))]["text"].strip()
    whole = DIGEST.read_text(encoding="utf-8").splitlines(True)
    kept = [ln for ln in whole if ln.rstrip() != gone]
    assert len(kept) == len(whole) - 1, "the control must take out exactly one line"
    return "".join(kept)


def _digest_with_a_rule_missing_its_arrow() -> str:
    """AC2's control: the first rule line of the digest with its arrow turned into a hyphen."""
    whole = DIGEST.read_text(encoding="utf-8").splitlines(True)
    at = next(i for i, ln in enumerate(whole) if ln.startswith("- **") and " → " in ln)
    whole[at] = whole[at].replace(" → ", " - ", 1)
    return "".join(whole)


def _digest_without(line_id: str) -> str:
    """A copy of the new digest with the ONE line the reviewed candidate calls `line_id` taken out."""
    gone = next(ln["text"] for ln in load(CANDIDATES)["lines"] if ln["id"] == line_id).strip()
    whole = DIGEST.read_text(encoding="utf-8").splitlines(True)
    kept = [ln for ln in whole if ln.rstrip() != gone]
    assert len(kept) == len(whole) - 1, f"the control must take out exactly one line ({line_id})"
    return "".join(kept)


def _digest_with_the_ratified_line_reworded() -> str:
    """Someone rewords the ratified check-in line in the digest and forgets its named entry: one word changed."""
    whole = DIGEST.read_text(encoding="utf-8")
    line = RATIFIED_DIGEST_ADDITIONS[0]["line"]
    assert whole.count(line) == 1, "the control needs the ratified line in the digest exactly once"
    return whole.replace(line, line.replace("Ordinary work goes on", "Ordinary work carries on"), 1)


def _reword_the_entry_and_the_digest_together() -> None:
    """Someone rewords the ratified line in the digest AND in its entry so the two still match, and leaves the reviewed hash."""
    original = RATIFIED_DIGEST_ADDITIONS[0]["line"]
    reworded = original.replace("Ordinary work goes on", "Ordinary work carries on")
    whole = DIGEST.read_text(encoding="utf-8")
    assert reworded != original and whole.count(original) == 1, "the control needs the ratified line in the digest exactly once"
    globals()["RATIFIED_DIGEST_ADDITIONS"] = tuple(dict(a, line=reworded) for a in RATIFIED_DIGEST_ADDITIONS)
    globals()["new_digest"] = lambda: whole.replace(original, reworded, 1)


def _digest_with_the_ratified_line_twice() -> str:
    """Someone pastes the ratified check-in line a second time: every line is a known one, so only a count notices."""
    whole = DIGEST.read_text(encoding="utf-8")
    line = RATIFIED_DIGEST_ADDITIONS[0]["line"]
    assert whole.count(line) == 1
    return whole.replace(line, line + "\n" + line, 1)


def _digest_with_a_stranger_line() -> str:
    """The new digest with one prose rule nobody mapped, added right after the title."""
    whole = DIGEST.read_text(encoding="utf-8")
    title = "# Boot Doctrine Digest\n"
    assert whole.count(title) == 1
    return whole.replace(title, title + "\n- **You add a line nobody mapped** → the digest holds a rule no inventory item accounts for.\n", 1)


def _entry_rules_changed(uid: str, change):
    """entry_rule_lines with ONE entry's lines changed by `change(lines)`: the mechanism removed or added."""
    original = entry_rule_lines
    return lambda u: change(list(original(u))) if u == uid else original(u)


def _tier_rows_changed(change):
    """tier_text with the tier's (rows, seps) changed by `change`; everything else byte for byte."""
    def text():
        tier = smt.parse(tier_index().read_text(encoding="utf-8"))
        rows, seps = change(list(tier.rows), list(tier.seps))
        return tier.before + "".join(r.text + s for r, s in zip(rows, seps)) + tier.after
    return text


CONTROLS = {
    # D1: the ratified row moved from first to second place; membership is unchanged, the order is not.
    "ratified-row-moved": ("RatifiedAdditionKept", lambda: globals().__setitem__(
        "tier_text", _tier_rows_changed(lambda rows, seps: ([rows[1], rows[0]] + rows[2:], seps)))),
    # D1: a 47th row, a second copy of a baseline row, inserted before the last row.
    "a-47th-row": ("RatifiedAdditionKept", lambda: globals().__setitem__(
        "tier_text", _tier_rows_changed(
            lambda rows, seps: (rows[:-1] + [rows[1]] + rows[-1:], seps[:-1] + [seps[0]] + seps[-1:])))),
    # The v5.1/v6 refresh (A209's rule 3): D11.08, the digest route added after D11.07, is deleted from the digest.
    "drop-d11-08": ("ObligationMapComplete", lambda: globals().__setitem__("new_digest", lambda: _digest_without("D11.08"))),
    # P30.2, the second rule v6 added on f01591218f07, is dropped from its entry.
    "drop-p30-2": ("PinsKeepTheirWords", lambda: globals().__setitem__(
        "entry_rule_lines", _entry_rules_changed("f01591218f07", lambda lines: lines[:1]))),
    # An entry gains a rule line the reviewed candidate does not hold.
    "extra-rule-line": ("PinsKeepTheirWords", lambda: globals().__setitem__(
        "entry_rule_lines", _entry_rules_changed("f0154869c23e", lambda lines: lines + ["**You add a rule nobody reviewed** → it is not in the reviewed lines."]))),
    # The digest gains a prose line the reviewed candidate does not hold.
    "extra-unmapped-digest-line": ("DigestShape", lambda: globals().__setitem__("new_digest", _digest_with_a_stranger_line)),
    # f01518e54ed1: someone rewords the ratified check-in line and forgets the named entry: the line is a stranger, the entry has no line.
    "ratified-line-reworded": ("DigestShape", lambda: globals().__setitem__("new_digest", _digest_with_the_ratified_line_reworded)),
    # f01518e54ed1: someone names a review event nobody sent (a well-formed id): the entry has no review.
    "review-event-made-up": ("DigestShape", lambda: globals().__setitem__(
        "RATIFIED_DIGEST_ADDITIONS", tuple(dict(a, review="evt_0000000000000000_1") for a in RATIFIED_DIGEST_ADDITIONS))),
    # f01518e54ed1: someone points the review at a REAL Metis event about a different task (her box ruling): a sender check alone passes it.
    "review-event-other-work": ("DigestShape", lambda: globals().__setitem__(
        "RATIFIED_DIGEST_ADDITIONS", tuple(dict(a, review="evt_18a966e2925916eb_00002827") for a in RATIFIED_DIGEST_ADDITIONS))),
    # f01518e54ed1: someone points the review at a real event about THIS task that Metis did not send (the review request itself).
    "review-event-from-another-sender": ("DigestShape", lambda: globals().__setitem__(
        "RATIFIED_DIGEST_ADDITIONS", tuple(dict(a, review="evt_77d684f9bd08c49c_00000007") for a in RATIFIED_DIGEST_ADDITIONS))),
    # f01518e54ed1: someone points the D13 amendment's review at a real Metis event about a different task.
    "amendment-review-other-work": ("ObligationMapComplete", lambda: globals().__setitem__(
        "MAP_AMENDMENTS", tuple(dict(a, review="evt_18a966e2925916eb_00002827") for a in MAP_AMENDMENTS))),
    # f01518e54ed1: someone pastes the ratified line twice: each line is a known one, so only a count catches it.
    "ratified-line-duplicated": ("DigestShape", lambda: globals().__setitem__("new_digest", _digest_with_the_ratified_line_twice)),
    # f01518e54ed1: someone rewords the entry AND the digest to match, and leaves the reviewed hash: the wording is no longer the reviewed one.
    "ratified-entry-reworded-with-the-digest": ("DigestShape", lambda: _reword_the_entry_and_the_digest_together()),
    # f01518e54ed1: someone drops the D13 amendment: the map calls D13 fully retained again against a line that lost half its trigger.
    "d13-amendment-dropped": ("ObligationMapComplete", lambda: globals().__setitem__("MAP_AMENDMENTS", ())),
    # AC1: one line the map points at is gone from the digest; the check fails naming the inventory item.
    "drop-mapped-line": ("ObligationMapComplete", lambda: globals().__setitem__("new_digest", _digest_without_a_mapped_line)),
    # AC2: one rule line has lost its arrow.
    "digest-line-loses-arrow": ("DigestShape", lambda: globals().__setitem__("new_digest", _digest_with_a_rule_missing_its_arrow)),
    # AC3: one entry body has been edited (a character appended after its front matter).
    "pin-body-edited": ("PinsKeepTheirWords", lambda: globals().__setitem__(
        "entry_text", lambda uid: (ENTRIES / f"{uid}.md").read_text(encoding="utf-8") + "x")),
    # The cure: the regex reader (outer quotes stripped, escapes left) put back: the quoted rules read wrong.
    "regex-reader": ("RuleReadAsYaml", lambda: setattr(smt, "entry_rules", regex_entry_rules)),
    # AC4: the curator's old contract, rebuilding membership from tier: current: 32 rows drop out.
    "rebuild-from-tier-current": ("MembershipFrozen", lambda: setattr(smt, "render", rebuild_from_tier_current)),
    # AC5: the skill's old studio step, a hand-appended line: the rendered-equals-file check fails.
    "skill-hand-appends": ("OneRendererEveryWriter", lambda: globals().__setitem__(
        "skill_text", lambda: SKILL.read_text(encoding="utf-8").replace("tropo-memory-tier.py add <uid>", "(hand-append)"))),
}


def _run(cls: str) -> bool:
    suite = unittest.defaultTestLoader.loadTestsFromName(cls, sys.modules[__name__])
    return unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--control":
        name = sys.argv[2]
        if name not in CONTROLS:
            print("unknown control; known: " + ", ".join(CONTROLS))
            sys.exit(2)
        cls, regress = CONTROLS[name]
        if not _run(cls):
            print("126: the positive failed; the control is not established")
            sys.exit(126)
        regress()
        if _run(cls):
            print("126: the regression did not change the verdict")
            sys.exit(126)
        sys.exit(1)
    unittest.main(verbosity=2)
