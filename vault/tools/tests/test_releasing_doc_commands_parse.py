"""Every command printed in RELEASING.md parses with the flags shown.

WHY THIS IS A TEST AND NOT A SENTENCE. RELEASING.md carried this line from 2026-09-08:
"Every command on this page is the subcommand form and has been run with `--help` to
confirm it parses with the flags shown." It was true when written. Then AC9 removed
`--activation-uid` from the publisher's `promote` and `stage`, and the page kept printing
it for both — so the document's one claim about its own reliability was itself the claim
that had gone stale, and a founder pasting the headline command got a refusal at the moment
they were trying to ship.

That is the studio's dominant defect family wearing a document: one fact (the publisher's
input contract), two readers (the tool and this page), one updated. The cure for a promise
that decays is not a better promise. It is a reader that re-derives the fact every run.

WHAT THIS DOES NOT CLAIM. Parsing is not correctness: a command can parse and still be the
wrong thing to run. This proves only that no printed line is dead on arrival, which is the
specific failure measured twice on this page.

talos-t84, 2026-09-18, after finding both dead commands while rewriting the page for v1.99.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
# The page's source lives under vault/templates/root-docs/ in the studio that builds
# releases; the box ships it as RELEASING.md at the root. Reading only the source path made
# this module fail to COLLECT in every shipped box, which the build's shipped-tests-collect
# check refused on the first v1.99.0 build (metis-g136, 2026-09-18). Read whichever exists.
_DOC_CANDIDATES = (STUDIO / "vault" / "templates" / "root-docs" / "RELEASING.md",
                   STUDIO / "RELEASING.md")
DOC = next((p for p in _DOC_CANDIDATES if p.is_file()), _DOC_CANDIDATES[0])

#: A fenced line invoking a studio tool: `python3 vault/tools/<tool> [subcommand] [--flags]`
COMMAND = re.compile(r"^python3 (vault/tools/[^\s]+)(.*)$", re.M)


def documented_commands():
    if not DOC.is_file():
        # Neither location holds the page: nothing to extract. The count test below then
        # fails loudly by name, rather than the whole module failing to collect.
        return []
    text = DOC.read_text(encoding="utf-8")
    out, seen = [], set()
    for tool, rest in COMMAND.findall(text):
        parts = rest.strip().split()
        subcmd = parts[0] if parts and not parts[0].startswith("--") else None
        flags = tuple(re.findall(r"--[a-z-]+", rest))
        key = (tool, subcmd, flags)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def test_the_page_actually_prints_commands():
    """The guard's own subject. A regex that matches nothing passes every assertion below
    it, so the count is asserted before anything is checked against it — otherwise a
    reformat of the page silently turns this whole file into a no-op."""
    assert len(documented_commands()) >= 6, (
        "RELEASING.md printed fewer commands than expected — either the page changed shape "
        "or the extractor stopped matching it, and a green run below would mean nothing")


@pytest.mark.parametrize("tool,subcmd,flags", documented_commands(),
                         ids=lambda v: str(v) if not isinstance(v, tuple) else "-".join(v))
def test_every_documented_command_parses(tool, subcmd, flags):
    argv = [sys.executable, str(STUDIO / tool)] + ([subcmd] if subcmd else []) + ["--help"]
    proc = subprocess.run(argv, capture_output=True, text=True, cwd=str(STUDIO), timeout=120)
    help_text = proc.stdout + proc.stderr
    assert "usage:" in help_text.lower(), (
        "%s %s --help did not print a usage line; the documented command names a tool or "
        "subcommand that does not exist" % (tool, subcmd or ""))
    missing = [f for f in flags if f not in help_text]
    assert not missing, (
        "RELEASING.md prints `%s %s %s` but %s does not accept %s — a printed command that "
        "fails when run is the same defect in a release doc as in a shipped box"
        % (tool, subcmd or "", " ".join(flags), tool, ", ".join(missing)))
