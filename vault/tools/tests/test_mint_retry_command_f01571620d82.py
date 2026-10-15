#!/usr/bin/env python3
"""f01571620d82: a refused or template-less mint should name the governed way out.

A MindBridge agent asked for `--type playbook` (mint mode disabled) and was told the
list of mintable types and nothing else. The next thing it did was take a bare uid with
`--kind file` and hand-author a governed file under a bare filename. The capability it
needed already existed: `--type document --author <slug> --title "<title>"` mints a
complete governed document named `<slug>-<uid>.md`. The refusal now prints that retry,
filled with the caller's own author and title, and prints it ONLY when `document` really
is mintable, so it never advertises a command that would itself refuse.

Each check is a plain function used twice: against the real code (must pass) and under a
MUTATION of the mechanism it names (must FAIL).
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import template_leg  # noqa: E402

CLI = TOOLS / "tropo-mint-id.py"
TITLE = "Bob's \"thing\" $HOME"

ROWS_WITH_DOCUMENT = [
    {"type": "document", "mint_mode": "human"},
    {"type": "task", "mint_mode": "human"},
    {"type": "playbook", "mint_mode": "disabled"},
]
ROWS_WITHOUT_DOCUMENT = [
    {"type": "task", "mint_mode": "human"},
    {"type": "playbook", "mint_mode": "disabled"},
]


def load_cli():
    spec = importlib.util.spec_from_file_location("tropo_mint_id_f01571620d82", str(CLI))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_cli(*argv):
    """The CLI's main() in-process, so a control can patch the library under it."""
    cli = load_cli()
    err, out = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, "argv", ["tropo-mint-id.py", *argv]):
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = cli.main()
    return code, out.getvalue(), err.getvalue()


def retry_tokens(message: str):
    """The retry command the refusal printed, split the way a shell would."""
    start = message.index("python3 vault/tools/tropo-mint-id.py")
    return shlex.split(message[start:].strip())


def old_hint(rows, required_mode):
    """The refusal before f01571620d82, verbatim: the list and nothing else."""
    ok = sorted(r["type"] for r in rows if r.get("mint_mode") == required_mode)
    if not ok:
        return f"No type currently carries mint_mode {required_mode!r}."
    return "Types you CAN mint this way: " + ", ".join(ok) + ". (Same list: tropo-mint-id.py --list-types.)"


# ---------------------------------------------------------------------------
# The checks
# ---------------------------------------------------------------------------


def check_refusal_prints_a_retry_when_document_is_mintable():
    hint = template_leg._mintable_hint(ROWS_WITH_DOCUMENT, "human")
    assert "Types you CAN mint this way: document, task." in hint, hint
    assert '--type document --author <your-agent-slug> --title "<what it is>"' in hint, hint


def check_no_retry_is_advertised_when_document_is_not_mintable():
    hint = template_leg._mintable_hint(ROWS_WITHOUT_DOCUMENT, "human")
    assert "--type document" not in hint, hint
    assert "Types you CAN mint this way: task." in hint, hint


def check_the_filled_retry_round_trips_through_a_shell():
    msg = template_leg._mintable_hint(ROWS_WITH_DOCUMENT, "human")
    filled = template_leg.fill_retry_command(msg, "talos-t103", TITLE)
    assert "<your-agent-slug>" not in filled and "<what it is>" not in filled, filled
    tokens = retry_tokens(filled)
    assert tokens[:4] == ["python3", "vault/tools/tropo-mint-id.py", "--type", "document"], tokens
    assert tokens[tokens.index("--author") + 1] == "talos-t103", tokens
    assert tokens[tokens.index("--title") + 1] == TITLE, "the title did not survive shell quoting: %r" % tokens


def check_the_cli_refusal_carries_a_retry_made_of_real_flags_and_a_real_type():
    code, out, err = run_cli("--type", "playbook", "--author", "talos-t103", "--title", TITLE)
    assert code == 1, (code, err)
    assert "mint_mode 'disabled'" in err, err   # the original wording is still there
    tokens = retry_tokens(err)
    assert tokens[tokens.index("--title") + 1] == TITLE, tokens
    # every flag the retry uses exists in the tool's own parser, and its type is on its own list
    help_text = io.StringIO()
    with mock.patch.object(sys, "argv", ["tropo-mint-id.py", "--help"]):
        with contextlib.redirect_stdout(help_text), contextlib.redirect_stderr(io.StringIO()):
            try:
                load_cli().main()
            except SystemExit:
                pass
    for flag in (t for t in tokens if t.startswith("--")):
        assert flag in help_text.getvalue(), "the retry uses %s, which the CLI does not accept" % flag
    code2, listed, _ = run_cli("--list-types")
    assert code2 == 0 and tokens[tokens.index("--type") + 1] in listed.split(), listed


class MintRetryCommandTests(unittest.TestCase):
    """MUTATIONS (verdict flips), applied by the control tests below: the hint returns
    to its old list-only form; `fill_retry_command` stops filling; the
    `document`-is-mintable guard is dropped."""

    def test_the_refusal_prints_a_retry_when_document_is_mintable(self):
        check_refusal_prints_a_retry_when_document_is_mintable()

    def test_no_retry_is_advertised_when_document_is_not_mintable(self):
        check_no_retry_is_advertised_when_document_is_not_mintable()

    def test_a_retry_is_only_for_the_human_mode_question(self):
        self.assertNotIn("--type document", template_leg._mintable_hint(ROWS_WITH_DOCUMENT, "disabled"))

    def test_the_filled_retry_round_trips_through_a_shell(self):
        check_the_filled_retry_round_trips_through_a_shell()

    def test_a_message_without_the_retry_is_left_alone(self):
        self.assertEqual("some other refusal", template_leg.fill_retry_command("some other refusal", "a", "b"))

    def test_blanks_stay_placeholders_when_the_caller_gave_nothing(self):
        msg = template_leg._mintable_hint(ROWS_WITH_DOCUMENT, "human")
        self.assertEqual(msg, template_leg.fill_retry_command(msg, None, ""))

    def test_the_cli_refusal_carries_a_retry_made_of_real_flags_and_a_real_type(self):
        check_the_cli_refusal_carries_a_retry_made_of_real_flags_and_a_real_type()

    def test_an_unknown_type_gets_the_same_retry(self):
        code, _out, err = run_cli("--type", "nosuchtype", "--author", "talos-t103")
        self.assertEqual(1, code)
        self.assertIn("unknown type 'nosuchtype'", err)
        self.assertIn("--type document --author talos-t103 --title", err)

    def test_the_cli_refusal_writes_nothing(self):
        files = ROOT / "vault" / "files"
        before = sorted(p.name for p in files.iterdir())
        run_cli("--type", "playbook", "--author", "talos-t103", "--title", "x")
        self.assertEqual(before, sorted(p.name for p in files.iterdir()))

    # -- controls: remove the mechanism, the verdict must flip ----------------

    def test_control_the_old_list_only_hint_fails_the_retry_checks(self):
        with mock.patch.object(template_leg, "_mintable_hint", old_hint):
            for check in (check_refusal_prints_a_retry_when_document_is_mintable,
                          check_the_cli_refusal_carries_a_retry_made_of_real_flags_and_a_real_type):
                with self.subTest(check=check.__name__):
                    with self.assertRaises((AssertionError, ValueError)):
                        check()

    def test_control_if_filling_is_removed_the_round_trip_fails(self):
        with mock.patch.object(template_leg, "fill_retry_command", lambda message, author, title: message):
            with self.assertRaises(AssertionError):
                check_the_filled_retry_round_trips_through_a_shell()

    def test_control_without_the_document_guard_a_dead_command_is_advertised(self):
        def always_advertise(rows, required_mode):
            return old_hint(rows, required_mode) + " Mint a document with: " + template_leg._RETRY_COMMAND
        with mock.patch.object(template_leg, "_mintable_hint", always_advertise):
            with self.assertRaises(AssertionError):
                check_no_retry_is_advertised_when_document_is_not_mintable()

    def test_control_the_baseline_checks_pass_against_the_real_code(self):
        """So a red above means the mutation took, not that the fixture can never pass."""
        check_refusal_prints_a_retry_when_document_is_mintable()
        check_no_retry_is_advertised_when_document_is_not_mintable()
        check_the_filled_retry_round_trips_through_a_shell()
        check_the_cli_refusal_carries_a_retry_made_of_real_flags_and_a_real_type()


if __name__ == "__main__":
    unittest.main()
