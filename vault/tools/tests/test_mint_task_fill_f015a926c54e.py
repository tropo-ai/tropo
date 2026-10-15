#!/usr/bin/env python3
"""L3 f015a926c54e: `tropo-mint-id --type task` takes the task's required values as arguments.

THE DEFECT. The mint CLI takes `--title` and `--author` but not the task's required fields, so every task is written with
`<!-- REQUIRED -->` placeholders for requested-by, requested-of, intent, what-to-do, verification and the method; five
tasks minted by hand on 2026-10-05 each needed a full rewrite of the file before they passed `tropo-check-one`.

THE SHAPE (A209's brief says "each filling its token"; the task template has no MINT token for any of these, they are
comment slots, and the template leg's token set is fixed, so the arguments fill the SLOTS after the stamp, and an argument
with no slot is refused by name; see the L3 report).

Every test here goes through the real CLI in a temp Studio, the production entry point, with a refusal checked to have
created nothing. Reds at the red commit, by kind: the argument tests are ASSERTION reds (the CLI exits 2 on an unknown
flag, so the assertions on the exit and the file fail); `FillModule` is an ERROR red (`lib/mint_fill.py` not built).
"""
from __future__ import annotations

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

REQUESTER = "cdf9b3ad"
ASSIGNEE = "34cf0f1c"
INTENT = "Why this exists.\n\nA second paragraph, because a shell argument is a poor carrier for paragraphs."
WHAT = "1. Read the thing.\n2. Change the thing.\n\n```python\nprint('code is fine in a body')\n```"
VERIFY = "- The observable result.\n- A second criterion."

#: What a task minted with NO fill arguments looks like, with the per-Studio values in braces. The bytes must not move.
GOLDEN_DEFAULT = '''---
uid: '{uid}'
type: task
title: "Golden task"
status: new
requested_by: "<!-- REQUIRED: entity UID requesting this task -->"
requested_of: "<!-- REQUIRED: entity UID asked to accept this task -->"
member_of:
  - "{project}"  # grounded at mint from the vault-entity's inbox_project (template default 2d5f9b04 is not live in this Studio)
state: active
created: '{date}'
created_by: "talos-t107"
created_by_activation_uid: null
modified: '{date}'
modified_by: "talos-t107"
schema_version: 2
capsule_version: '{capsule_version}'
governed_by: 8dd772a0
---

# Golden task

## Intent
<!-- REQUIRED: why this task exists, what problem it solves, and what happens if it is never done -->

## What to Do
<!-- REQUIRED: concrete scope and steps sufficient for a cold-booting agent to execute -->

## Verification
<!-- REQUIRED: observable acceptance criteria -->

**Verification method:** <!-- REQUIRED: choose cold-boot, manual, or peer-review -->
<!-- OPTIONAL: if useful, explain why this method fits -->
'''

ALL_FLAGS = (
    "--requested-by", REQUESTER, "--requested-of", ASSIGNEE,
    "--intent", INTENT, "--what-to-do", WHAT, "--verification", VERIFY,
    "--verification-method", "peer-review",
)


class TaskStudio(unittest.TestCase):
    """One temp Studio for the class: the task capsule, template and registry, the tools beside them, a built index."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="mint-task-fill-")).resolve()
        cls.root = cls.tmp
        (cls.root / ".tropo").mkdir()
        (cls.root / "vault" / "files").mkdir(parents=True)
        capsules = cls.root / "vault" / "capsules"
        (capsules / "templates").mkdir(parents=True)
        for kind in ("task", "note"):          # note: a second type, so a fill argument can be refused for a type with no slots
            shutil.copy2(ROOT / "vault" / "capsules" / f"tropo-{kind}.capsule.md", capsules / f"tropo-{kind}.capsule.md")
            shutil.copy2(ROOT / "vault" / "capsules" / "templates" / f"{kind}.template.md", capsules / "templates" / f"{kind}.template.md")
        from lib import template_leg
        (capsules / "mint-registry.json").write_bytes(template_leg.build_mint_registry_bytes(cls.root))
        cls.tools = cls.root / "vault" / "tools"
        cls.tools.mkdir()
        for name in ("tropo-rebuild-index.py", "tropo-generate-relations-header.py", "tropo-navblock-strip.py",
                     "tropo-generate-mint-registry.py", "tropo-mint-id.py", "tropo-check-one.py"):
            shutil.copy2(TOOLS / name, cls.tools / name)
        shutil.copytree(TOOLS / "lib", cls.tools / "lib")
        built = subprocess.run([sys.executable, str(cls.tools / "tropo-rebuild-index.py"), "--apply", "--skip-rehydrate",
                                "--vault-path", str(cls.root)], cwd=cls.root, capture_output=True, text=True)
        assert built.returncode == 0, built.stdout + built.stderr
        cls.default_uid, cls.default_text = cls.mint_default()
        cls.project = re.search(r'member_of:\n  - "([0-9a-f]+)"', cls.default_text).group(1)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, True)

    @classmethod
    def run_mint(cls, *flags, title="Golden task"):
        return subprocess.run([sys.executable, str(cls.tools / "tropo-mint-id.py"), "--type", "task", "--author", "talos-t107",
                               "--title", title, *flags], cwd=cls.root, capture_output=True, text=True)

    @classmethod
    def mint_default(cls):
        done = cls.run_mint()
        assert done.returncode == 0, done.stderr
        uid = done.stdout.strip().splitlines()[0]
        return uid, (cls.root / "vault" / "files" / f"{uid}.md").read_text(encoding="utf-8")

    def minted(self, *flags, title="Golden task"):
        done = self.run_mint(*flags, title=title)
        self.assertEqual(done.returncode, 0, done.stderr)
        uid = done.stdout.strip().splitlines()[0]
        return uid, (self.root / "vault" / "files" / f"{uid}.md").read_text(encoding="utf-8")

    def files(self):
        return sorted(p.name for p in (self.root / "vault" / "files").iterdir())

    def check_one(self, uid):
        return subprocess.run([sys.executable, str(self.tools / "tropo-check-one.py"), uid, "--vault-path", str(self.root)],
                              cwd=self.root, capture_output=True, text=True)

    def refused(self, *flags, naming=(), reason, title="Golden task"):
        """The mint is refused for THE REASON GIVEN, says so by name, and creates nothing.

        `reason` is required and is checked in the message: argparse rejects an unknown flag with exit 2 and a message
        that names the flag, so without it every refusal test here would pass on the tree that has no such flag."""
        before = self.files()
        done = self.run_mint(*flags, title=title)
        self.assertNotEqual(done.returncode, 0, "the refusal exited 0")
        self.assertNotIn("unrecognized arguments", done.stderr, "refused by argparse: the flag does not exist yet")
        self.assertIn(reason, done.stderr)
        for word in naming:
            self.assertIn(word, done.stderr)
        self.assertEqual(self.files(), before, "a refused mint left a file behind")
        return done


class NothingSuppliedIsToday(TaskStudio):
    def test_the_bytes_with_no_fill_argument_are_the_template_stamped_as_before(self):
        uid, text = self.minted()
        capsule_version = re.search(r"capsule_version: '([^']+)'", text).group(1)
        date = re.search(r"created: '([^']+)'", text).group(1)
        self.assertEqual(text, GOLDEN_DEFAULT.format(uid=uid, project=self.project, date=date, capsule_version=capsule_version))

    def test_check_one_fails_a_default_task_on_exactly_the_six_slots(self):
        uid, _ = self.minted()
        done = self.check_one(uid)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout.count("required placeholder survived"), 6)


class AllArgumentsSupplied(TaskStudio):
    def test_a_task_with_every_argument_has_no_placeholder_and_passes_check_one(self):
        uid, text = self.minted("--member-of", self.project, *ALL_FLAGS)
        self.assertNotIn("<!--", text)
        done = self.check_one(uid)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_each_value_lands_where_its_placeholder_was(self):
        uid, text = self.minted("--member-of", self.project, *ALL_FLAGS)
        self.assertIn(f'requested_by: "{REQUESTER}"\n', text)
        self.assertIn(f'requested_of: "{ASSIGNEE}"\n', text)
        self.assertIn(f'member_of:\n  - "{self.project}"\n', text)
        self.assertIn(f"## Intent\n{INTENT}\n\n## What to Do\n", text)
        self.assertIn(f"## What to Do\n{WHAT}\n\n## Verification\n", text)
        self.assertIn(f"## Verification\n{VERIFY}\n\n**Verification method:** peer-review\n", text)

    def test_the_title_the_stamp_and_the_rest_of_the_frontmatter_are_untouched(self):
        uid, text = self.minted("--member-of", self.project, *ALL_FLAGS)
        for line in ("type: task", 'title: "Golden task"', "status: new", "state: active", "schema_version: 2",
                     "governed_by: 8dd772a0", f"uid: '{uid}'"):
            self.assertIn(line + "\n", text)

    def test_the_member_of_may_repeat(self):
        _, text = self.minted("--member-of", self.project, "--member-of", self.project)
        self.assertEqual(text.count(f'  - "{self.project}"'), 2)


class OneArgumentAtATime(TaskStudio):
    """The pair control: supplying one value fills exactly that slot and leaves the other five as they were."""

    SLOTS = {
        "--requested-by": (REQUESTER, 'requested_by: "' + REQUESTER + '"', "entity UID requesting this task"),
        "--requested-of": (ASSIGNEE, 'requested_of: "' + ASSIGNEE + '"', "entity UID asked to accept this task"),
        "--intent": ("Why.", "## Intent\nWhy.\n", "why this task exists"),
        "--what-to-do": ("Do it.", "## What to Do\nDo it.\n", "concrete scope and steps"),
        "--verification": ("Observe it.", "## Verification\nObserve it.\n", "observable acceptance criteria"),
        "--verification-method": ("manual", "**Verification method:** manual\n", "choose cold-boot, manual, or peer-review"),
    }

    def test_each_argument_fills_its_own_slot_and_no_other(self):
        for flag, (value, landed, gone) in self.SLOTS.items():
            with self.subTest(flag=flag):
                uid, text = self.minted(flag, value)
                self.assertIn(landed, text)
                self.assertNotIn(gone, text)
                for other, (_, _, still) in self.SLOTS.items():
                    if other != flag:
                        self.assertIn(still, text, f"{flag} also filled the slot {other}")
                self.assertEqual(self.check_one(uid).stdout.count("required placeholder survived"), 5)


class FromAFile(TaskStudio):
    def test_long_text_arrives_from_a_file_exactly(self):
        for flag, slot_open, slot_close in (("--intent-file", "## Intent\n", "\n\n## What to Do"),
                                            ("--what-to-do-file", "## What to Do\n", "\n\n## Verification"),
                                            ("--verification-file", "## Verification\n", "\n\n**Verification method:**")):
            with self.subTest(flag=flag):
                source = self.tmp / "text.md"
                source.write_text(INTENT + "\n", encoding="utf-8")
                _, text = self.minted(flag, str(source))
                self.assertIn(slot_open + INTENT + slot_close, text)

    def test_a_file_with_crlf_line_endings_lands_with_lf(self):
        source = self.tmp / "crlf.md"
        source.write_bytes(b"one\r\ntwo\r\n")
        _, text = self.minted("--intent-file", str(source))
        self.assertIn("## Intent\none\ntwo\n\n## What to Do", text)
        self.assertNotIn("\r", text)

    def test_the_argument_and_the_file_together_are_refused_naming_both(self):
        source = self.tmp / "both.md"
        source.write_text("from the file\n")
        self.refused("--intent", "inline", "--intent-file", str(source), naming=("--intent", "--intent-file"), reason="use one")

    def test_a_missing_file_is_refused_naming_the_path(self):
        self.refused("--intent-file", str(self.tmp / "no-such-file.md"), naming=("no-such-file.md",), reason="cannot read")

    def test_an_empty_file_is_refused(self):
        source = self.tmp / "empty.md"
        source.write_text("\n  \n")
        self.refused("--intent-file", str(source), naming=("--intent-file", "empty.md"), reason="is empty")


class Refusals(TaskStudio):
    def test_an_argument_with_no_slot_in_the_template_is_refused_by_name(self):
        """--priority: the task template has no priority field."""
        done = self.refused("--priority", "p2", naming=("priority", "task"), reason="has no priority slot")
        self.assertNotIn("Traceback", done.stderr)

    def test_a_value_that_is_not_a_governed_uid_is_refused_for_the_two_uid_slots(self):
        for flag in ("--requested-by", "--requested-of"):
            for bad in ("argus", "cdf9b3a", 'cdf9b3ad"\nstatus: done', ""):
                with self.subTest(flag=flag, value=bad):
                    self.refused(flag, bad, naming=(flag,), reason="governed uid")

    def test_a_method_outside_the_three_is_refused_and_the_three_are_named(self):
        self.refused("--verification-method", "banana", naming=("cold-boot", "manual", "peer-review", "banana"), reason="must be one of")

    def test_blank_text_is_refused(self):
        for flag in ("--intent", "--what-to-do", "--verification"):
            with self.subTest(flag=flag):
                self.refused(flag, "   ", naming=(flag,), reason="is blank")

    def test_a_member_of_that_is_not_a_live_project_here_is_refused_not_regrounded(self):
        self.refused("--member-of", "deadbeef", naming=("deadbeef",), reason="not a live project")

    def test_a_member_of_that_is_a_live_record_but_not_a_project_is_refused(self):
        """The default task minted in setUpClass is a live record in the index, and not a project."""
        self.refused("--member-of", self.default_uid, naming=(self.default_uid,), reason="not a live project")

    def test_a_fill_argument_without_type_is_refused(self):
        done = subprocess.run([sys.executable, str(self.tools / "tropo-mint-id.py"), "--intent", "x"], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("unrecognized arguments", done.stderr)
        self.assertIn("--intent", done.stderr)
        self.assertIn("needs --type", done.stderr)

    def test_a_mint_token_in_the_text_is_refused_not_stamped(self):
        self.refused("--intent", "uses <<MINT:uid>> in prose", naming=("--intent",), reason="mint token")


class OtherTypes(TaskStudio):
    def test_a_fill_argument_for_a_type_with_no_slot_table_is_refused_naming_the_type(self):
        done = subprocess.run([sys.executable, str(self.tools / "tropo-mint-id.py"), "--type", "note", "--author", "talos-t107",
                               "--intent", "x"], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("unrecognized arguments", done.stderr)
        self.assertIn("has no fill slots", done.stderr)
        self.assertIn("note", done.stderr)
        self.assertIn("--intent", done.stderr)


class SuppliedProseIsNeverScanned(TaskStudio):
    """Metis review 310: an `--intent` holding a fenced `member_of:` example, with `--member-of`, was refused as a second
    template slot. The CLI mints it, from an argument and from a file alike, and the example stays literal."""

    EXAMPLE = "Keep this example literal:\n```yaml\nmember_of:\n  - abcdef12\n```"

    def flags(self, intent_flag, intent_value):
        return ("--member-of", self.project, "--requested-by", REQUESTER, "--requested-of", ASSIGNEE,
                intent_flag, intent_value, "--what-to-do", WHAT, "--verification", VERIFY,
                "--verification-method", "peer-review")

    #: Argus A209's gate: prose that holds a `---` rule line as well. The frontmatter is the ORIGINAL text's, so supplied
    #: prose can never move its end; this pins that, for the argument and for the file.
    EXAMPLE_WITH_RULES = ("Before the rule.\n\n---\n\nKeep this example literal:\n```yaml\nmember_of:\n  - abcdef12\n```\n\n"
                          "---\n\nAfter the rule.")

    def assert_minted_right(self, uid, text, example=None):
        example = self.EXAMPLE if example is None else example
        self.assertEqual(text.count(f'member_of:\n  - "{self.project}"\n'), 1, "the real membership, once")
        self.assertEqual(text.count("member_of:\n  - abcdef12\n"), 1, "the example, literally, once")
        self.assertIn(f"## Intent\n{example}\n\n## What to Do\n", text)
        done = self.check_one(uid)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_intent_argument_holding_rule_lines_and_a_member_of_example_mints_with_member_of(self):
        uid, text = self.minted(*self.flags("--intent", self.EXAMPLE_WITH_RULES))
        self.assert_minted_right(uid, text, self.EXAMPLE_WITH_RULES)

    def test_the_same_intent_with_rule_lines_from_a_file_mints_too(self):
        source = self.tmp / "intent-with-rules.md"
        source.write_text(self.EXAMPLE_WITH_RULES + "\n", encoding="utf-8")
        uid, text = self.minted(*self.flags("--intent-file", str(source)))
        self.assert_minted_right(uid, text, self.EXAMPLE_WITH_RULES)

    def test_an_intent_argument_holding_a_member_of_example_mints_with_member_of(self):
        uid, text = self.minted(*self.flags("--intent", self.EXAMPLE))
        self.assert_minted_right(uid, text)

    def test_the_same_intent_from_a_file_mints_too(self):
        source = self.tmp / "intent-with-example.md"
        source.write_text(self.EXAMPLE + "\n", encoding="utf-8")
        uid, text = self.minted(*self.flags("--intent-file", str(source)))
        self.assert_minted_right(uid, text)


class FillModule(unittest.TestCase):
    """`lib/mint_fill.py`: the pure text step, so the batch tool and the CLI share it."""

    def setUp(self) -> None:
        from lib import mint_fill
        self.mod = mint_fill

    def test_the_task_slot_table_names_its_flags(self):
        self.assertEqual(set(self.mod.slot_names("task")),
                         {"requested_by", "requested_of", "member_of", "intent", "what_to_do", "verification", "verification_method"})

    def test_a_type_with_no_table_has_no_slots(self):
        self.assertEqual(tuple(self.mod.slot_names("note")), ())

    def test_apply_with_no_values_returns_the_text_unchanged(self):
        text = GOLDEN_DEFAULT.format(uid="aaaaaaaa", project="bbbbbbbb", date="2026-10-06", capsule_version="4.10")
        self.assertEqual(self.mod.apply("task", text, {}), text)

    def test_text_with_crlf_or_lone_cr_lands_with_lf_whatever_read_it(self):
        """The CLI's text-mode file read already translates CRLF, so only the module sees an inline value or a binary
        read: the batch tool's."""
        text = GOLDEN_DEFAULT.format(uid="aaaaaaaa", project="bbbbbbbb", date="2026-10-06", capsule_version="4.10")
        result = self.mod.apply("task", text, {"intent": "one\r\ntwo\rthree"})
        self.assertIn("## Intent\none\ntwo\nthree\n\n## What to Do", result)
        self.assertNotIn("\r", result)

    def test_a_slot_found_twice_is_refused_and_not_filled_once(self):
        text = GOLDEN_DEFAULT.format(uid="aaaaaaaa", project="bbbbbbbb", date="2026-10-06", capsule_version="4.10")
        block = "## Intent\n<!-- REQUIRED: why this task exists, what problem it solves, and what happens if it is never done -->\n"
        self.assertIn(block, text)
        with self.assertRaises(self.mod.MintFillRefusal) as raised:
            self.mod.apply("task", text.replace(block, block + block), {"intent": "x"})
        self.assertIn("intent", str(raised.exception))
        self.assertIn("2 times", str(raised.exception))

    def test_a_member_of_block_of_several_entries_is_replaced_whole(self):
        text = GOLDEN_DEFAULT.format(uid="aaaaaaaa", project="bbbbbbbb", date="2026-10-06", capsule_version="4.10")
        two = text.replace('  - "bbbbbbbb"', '  - "bbbbbbbb"  # first\n  - "dddddddd"')
        self.assertIn('  - "dddddddd"', two)
        result = self.mod.apply("task", two, {"member_of": ["cccccccc"]})
        self.assertIn('member_of:\n  - "cccccccc"\nstate: active', result)
        self.assertNotIn("bbbbbbbb", result)
        self.assertNotIn("dddddddd", result)

    def test_a_slot_that_is_not_in_the_text_is_refused_naming_it(self):
        with self.assertRaises(self.mod.MintFillRefusal) as raised:
            self.mod.apply("task", "---\ntype: task\n---\n\n# no slots here\n", {"intent": "x"})
        self.assertIn("intent", str(raised.exception))

    # Metis review 310: supplied prose took part in later slot discovery. Slots are found in the ORIGINAL stamped text.

    EXAMPLE = "Keep this example literal:\n```yaml\nmember_of:\n  - abcdef12\n```"

    def golden(self) -> str:
        return GOLDEN_DEFAULT.format(uid="aaaaaaaa", project="bbbbbbbb", date="2026-10-06", capsule_version="4.10")

    def filled(self, text: str, values: dict) -> str:
        """`apply` on input that is VALID: a refusal here is the defect, so it is a failing verdict, not a test error."""
        try:
            return self.mod.apply("task", text, values)
        except self.mod.MintFillRefusal as refusal:
            self.fail(f"a valid input was refused: {refusal}")

    def test_supplied_prose_holding_a_member_of_example_does_not_hide_the_real_member_of(self):
        result = self.filled(self.golden(), {"intent": self.EXAMPLE, "member_of": ["cccccccc"]})
        self.assertIn('member_of:\n  - "cccccccc"\nstate: active', result, "the real block, in the frontmatter, is filled")
        self.assertEqual(result.count("member_of:\n  - abcdef12\n"), 1, "the example is kept literally, once")
        self.assertNotIn("bbbbbbbb", result)

    def test_prose_holding_other_slot_shaped_lines_is_kept_and_the_real_slots_still_fill(self):
        example = ('Examples:\n```yaml\nrequested_by: "<!-- REQUIRED: a uid -->"\n```\n'
                   '```markdown\n## What to Do\n<!-- REQUIRED: steps -->\n```')
        result = self.filled(self.golden(), {"intent": example, "requested_by": "cccccccc", "what_to_do": "Do it."})
        self.assertIn('\nrequested_by: "cccccccc"\n', result)
        self.assertIn("\n## What to Do\nDo it.\n", result)
        self.assertIn('requested_by: "<!-- REQUIRED: a uid -->"\n```', result, "the example in the prose was kept")
        self.assertIn("## What to Do\n<!-- REQUIRED: steps -->\n```", result, "the example in the prose was kept")

    def test_a_member_of_example_in_the_templates_own_body_is_not_a_second_slot(self):
        text = self.golden().replace("# Golden task\n", "# Golden task\n\n```yaml\nmember_of:\n  - dddddddd\n```\n", 1)
        result = self.filled(text, {"member_of": ["cccccccc"]})
        self.assertIn('member_of:\n  - "cccccccc"\nstate: active', result)
        self.assertIn("member_of:\n  - dddddddd\n", result, "the template's own example is left alone")

    def test_a_rule_line_in_the_templates_own_body_does_not_stretch_the_frontmatter(self):
        """The frontmatter ends at the FIRST closing fence. A horizontal rule further down the template's own body, after an
        example that looks like a slot, must not pull that example into the frontmatter: a greedy or last-fence reading
        would make `member_of` 'found 2 times' (Argus A209's MF2, the one his gate found no test for)."""
        text = self.golden().replace(
            "# Golden task\n", "# Golden task\n\n```yaml\nmember_of:\n  - dddddddd\n```\n\n---\n\nAfter the rule.\n", 1)
        result = self.filled(text, {"member_of": ["cccccccc"]})
        self.assertIn('member_of:\n  - "cccccccc"\nstate: active', result)
        self.assertIn("member_of:\n  - dddddddd\n", result, "the example above the rule is left alone")
        self.assertIn("\n---\n\nAfter the rule.\n", result)

    def test_metadata_slots_are_found_in_the_frontmatter_only(self):
        """`member_of`, `requested_by` and `requested_of` are frontmatter fields: a slot-shaped line in the body is not one,
        so a text with it ONLY in the body has no such slot to fill."""
        for name, line in (("member_of", "member_of:\n  - dddddddd\n"),
                           ("requested_by", 'requested_by: "<!-- REQUIRED: a uid -->"\n')):
            with self.subTest(slot=name):
                text = "---\ntype: task\n---\n\n```yaml\n" + line + "```\n"
                value = ["cccccccc"] if name == "member_of" else "cccccccc"
                with self.assertRaises(self.mod.MintFillRefusal) as raised:
                    self.mod.apply("task", text, {name: value})
                self.assertIn(name, str(raised.exception))
                self.assertIn("not found", str(raised.exception))

    def test_a_text_with_no_closed_frontmatter_fills_its_sections_and_has_no_metadata_slots(self):
        """No block at all, or a block that never closes (the repo's fence rule calls that no frontmatter): a section slot
        still fills, from the whole text, and a metadata slot is not found."""
        for label, text in (("no block", "# Untitled\n\n## Intent\n<!-- REQUIRED: why -->\n"),
                            ("never closed", "---\ntype: task\n\n## Intent\n<!-- REQUIRED: why -->\n")):
            with self.subTest(text=label):
                self.assertIn("## Intent\nBecause.\n", self.filled(text, {"intent": "Because."}))
                with self.assertRaises(self.mod.MintFillRefusal) as raised:
                    self.mod.apply("task", text, {"member_of": ["cccccccc"]})
                self.assertIn("member_of", str(raised.exception))
                self.assertIn("not found", str(raised.exception))

    def test_a_member_of_found_twice_in_the_frontmatter_is_still_refused(self):
        two = self.golden().replace("state: active\n", 'member_of:\n  - "eeeeeeee"\nstate: active\n', 1)
        with self.assertRaises(self.mod.MintFillRefusal) as raised:
            self.mod.apply("task", two, {"member_of": ["cccccccc"]})
        self.assertIn("member_of", str(raised.exception))
        self.assertIn("2 times", str(raised.exception))

    def test_every_slot_filled_at_once_lands_each_value_in_its_own_place(self):
        """Slots are filled at spans found in the original text: the later spans must not shift under the earlier ones."""
        values = {"requested_by": "cccccccc", "requested_of": "dddddddd", "member_of": ["eeeeeeee"],
                  "intent": "I.\n\nSecond paragraph.", "what_to_do": "W.", "verification": "V.",
                  "verification_method": "manual"}
        result = self.filled(self.golden(), values)
        self.assertNotIn("<!--", result)
        for landed in ('requested_by: "cccccccc"\n', 'requested_of: "dddddddd"\n', 'member_of:\n  - "eeeeeeee"\nstate: active',
                       "## Intent\nI.\n\nSecond paragraph.\n\n## What to Do\nW.\n\n## Verification\nV.\n\n"
                       "**Verification method:** manual\n"):
            self.assertIn(landed, result)


if __name__ == "__main__":
    unittest.main()
