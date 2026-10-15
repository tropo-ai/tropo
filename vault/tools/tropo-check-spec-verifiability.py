#!/usr/bin/env python3
"""Can a locked spec's acceptance criteria actually be verified — at its own layer?

Built 2026-08-25 by argus-a157, on Mike's standing direction that every stoppage
must leave the machinery stronger rather than merely unblocked. It exists
because two stoppages in one day were both invisible until someone tripped over
them at the worst moment, and both were mechanically detectable the whole time.

STOPPAGE 1 — THE PHANTOM TARGET. Dev-spec 5b608d28's AC4 committed the test
`test_completion_reads_producers_v192.py`. The file had never existed, at any
commit, on any branch. It went unnoticed because the acceptance command is
`python3 -m pytest -q <file>`, and pytest on a missing path prints "no tests ran
in 0.00s" and EXITS 0. Inside a batch of six acceptance runs it reads as benign.
A criterion had been reported built with nothing behind it.

STOPPAGE 2 — THE LAYER CYCLE. Dev-spec 1a478c48's AC5 required a First-Use Walk
in "a customer-shaped studio built from the v1.92 candidate box". That made the
spec undeliverable in principle: the release-plan lock refuses any member that
is not `done`; the spec was a member; and the candidate box cannot be built
until the plan is locked. Lock needs done needs walk needs box needs lock. The
same spec's AC6 states the very principle AC5 broke — a dev cycle's verdict must
not depend on release machinery.

WHAT THIS CHECKS, THEREFORE, IS TWO THINGS:

    TARGETS EXIST     every path a verify command names is really there, and a
                      command that would pass vacuously is refused.
    LAYER IS HONEST   no dev-spec criterion is verified by an artifact that only
                      exists after the release containing that spec.

WHY IT IS A SEPARATE TOOL RATHER THAN A VALIDATOR CHECK. The validator is the
enforcement surface everyone runs and a large shared file; this wants its own
fixtures and its own both-directions proof first. Wiring it into the default
validator pass is the obvious next step and is deliberately not done in the same
gesture that introduces it.

    python3 vault/tools/tropo-check-spec-verifiability.py
    python3 vault/tools/tropo-check-spec-verifiability.py --uid 1a478c48
    python3 vault/tools/tropo-check-spec-verifiability.py --json

EXIT CODES, matching the preflight's contract deliberately (a crash is not a
verdict): 0 clean · 2 at least one finding · 3 could not reach an answer ·
4 misuse.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

TOOLS = Path(__file__).resolve().parent
STUDIO_ROOT = TOOLS.parent.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import fast_yaml  # noqa: E402

#: WHEN each check is meaningful. A locked spec legitimately names targets that
#: do not exist yet — that is what building is, and 10 of 5b608d28's 18
#: committed-substrate entries were change_class NEW at lock time. Running the
#: existence check at lock would therefore flag every freshly-locked spec, which
#: is the false-finding generator this file's own comments warn against.
#:
#: So the two checks answer different questions at different moments:
#:   AT LOCK   is any criterion unsatisfiable IN PRINCIPLE? Release-coupling is
#:             knowable the moment the criterion is written; no build changes it.
#:             And since dev-spec v1.12 (argus-a186, 2026-09-19): a criterion
#:             whose evidence carries FORM_VERIFIED_MARKER tests what this spec
#:             builds and is judged on its form; every OTHER criterion claims it
#:             was run before the lock, so what it names must already exist,
#:             down to the class the command loads (PHANTOM-NAME).
#:   AT CLOSE  does every named target actually exist? This is the question that
#:             matters when a spec claims done, and the one that would have
#:             caught 5b608d28 AC4's phantom target.
#: Found by argus-a157 an hour after building the tool, by asking what it would
#: have said about a spec on the day it was locked rather than today.
AT_LOCK = "lock"
AT_CLOSE = "close"
PHASES = (AT_LOCK, AT_CLOSE)

EXIT_OK = 0
EXIT_FINDINGS = 2
EXIT_OPERATIONAL = 3
EXIT_MISUSE = 4

#: Commands that report success when handed a path that does not exist. This is
#: the whole mechanism behind stoppage 1, so it is named rather than described.
VACUOUS_ON_MISSING = ("pytest",)

#: Metis's release-wide measurement (2026-08-31): 41 of 92 v1.94 criteria name
#: `python3 <suite> -v -k <selector>` verify commands, and BOTH -k forms
#: report "Ran 0 tests ... OK" with exit 0 when the selector matches nothing —
#: a typo'd pattern, a renamed method, or a criterion nobody reached all read
#: as PASS having executed nothing. Partial builds report finished. The
#: selector's vacuity is statically checkable against the suite's own test
#: names, which is what _selector_is_vacuous does (offline, no execution).
_K_SELECTOR_RE = re.compile(
    r"""(?:^|\s)-k\s+(?:'([^']+)'|"([^"]+)"|(\S+))""")
# Three alternatives, not one backreference: a quoted selector may
# contain SPACES (-k 'genesis_pair_scopes or derivation'), and the
# optional-quote-plus-non-greedy form mis-captured those — the empty
# quote group let \S+? swallow the opening apostrophe, the captured
# pattern carried a leading quote, matched no test name, and the guard
# reported VACUOUS on a command that runs fine (Metis, 2026-08-31 — a
# false finding in a governance check trains people to skip it).

#: What a file reference looks like: a path ending in a short extension. Prose
#: containing a slash is not a path, and treating it as one produced seven false
#: PHANTOM-TARGETs on real specs.
_FILE_TOKEN_RE = re.compile(r"^[\w.\-/]+\.[A-Za-z0-9]{1,5}$")

#: Options whose value is a file the command WRITES. A written file cannot be
#: expected to exist before the command runs, so it is never an input target,
#: and nor is its directory: a writer may create it, and this check cannot know
#: whether it does (Metis G151's witness, f01580e85346). A writer that needs a
#: directory it does not make fails when it runs, and the run reports that.
OUTPUT_OPTIONS = ("--out", "--output")

#: A dev-spec criterion naming any of these is describing a release artifact —
#: something that exists only after the release which contains the spec. Kept
#: small and literal on purpose: a clever matcher here would produce false
#: findings on prose, and a false finding in a governance check is worse than a
#: missed one because it trains people to skip the check.
RELEASE_ARTIFACT_PHRASES = (
    "candidate box",
    "candidate sha",
    "the release candidate",
    "released box",
    "shipped box",
)


def _selector_is_vacuous(command: str, target_path: Path) -> bool:
    """True when a -k selector in `command` matches no test in the suite.

    unittest's -k matches substrings/fnmatch against test ids; a conservative
    approximation (substring OR fnmatch over `def test_*` names and class
    names) catches every real mismatch without executing anything. Only
    inspects the named suite file itself — a selector deliberately matching a
    test imported from elsewhere would false-positive, and no such criterion
    exists in this corpus (measured against the v1.94 specs).

    SEMANTICS BOUNDARY: unittest's -k is ONE pattern — no or-expressions.
    `-k 'a or b'` under unittest matches nothing and the runner reports
    "Ran 0 tests OK", so the guard firing VACUOUS on it is CORRECT for the
    python3-file -k family this corpus uses (bb3911f5's six commands among
    them). Pytest's -k dialect DOES parse or/and — a spec whose commands run
    under pytest with expression selectors could false-fire here; none exists
    in this corpus, and the moment one does, teach this function the dialect
    rather than widening the pattern blindly.
    """
    m = _K_SELECTOR_RE.search(command)
    if not m:
        return False
    import fnmatch
    pattern = next(g for g in m.groups() if g is not None)
    try:
        source = target_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    names = (re.findall(r"def\s+(test_\w+)", source)
             + re.findall(r"class\s+(\w+)", source))
    return not any(
        pattern in name or fnmatch.fnmatch(name, f"*{pattern}*")
        for name in names)


@dataclass
class Finding:
    uid: str
    criterion: str
    kind: str
    detail: str

    def render(self) -> str:
        return f"[{self.kind}] {self.uid} {self.criterion} — {self.detail}"


@dataclass
class SpecReport:
    uid: str
    title: str
    criteria: int = 0
    #: Criteria this tool COULD NOT inspect, because they are authored in the
    #: older prose shape — a bare list of strings with no verify block. Counted
    #: and reported, never silently skipped.
    #:
    #: This field exists because the first version DID silently skip them. Nine
    #: locked specs holding 32 criteria between them read as "0 criteria, 0
    #: findings" and the tool printed "clean". A reader written against one
    #: shape, quietly passing over another, green the whole time — the exact
    #: defect this instrument was built to catch, built into the instrument.
    #: Found by checking that the totals were plausible rather than trusting
    #: the word "clean".
    unreadable_shape: int = 0
    findings: List[Finding] = field(default_factory=list)


def _frontmatter(path: Path) -> Optional[Dict[str, Any]]:
    text = path.read_text(errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    try:
        parsed = fast_yaml.safe_load(text[3:end])
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def _command_targets(command: str) -> List[str]:
    """Every file a verify command names, in either shape it is written in.

    TWO SHAPES, AND THE FIRST VERSION KNEW ONLY ONE. A path-shaped token
    (`vault/tools/tests/x.py`) and a DOTTED MODULE SELECTOR
    (`python3 -m unittest vault.tools.tests.x`) both name a file; only the
    first contains a separator. Recognising just the first produced 134
    NO-TARGET findings the moment this check was widened to closed specs —
    every one of them false, and every one on a command that runs perfectly.

    That is the third false-finding generator this file has produced in a day,
    and the same lesson each time: a governance check that cries wolf teaches
    people to skip it, so a rule that cannot distinguish "names nothing" from
    "names it in a shape I do not parse" is not ready to be enforced.

    Deliberately not a shell parser: this must not need to be correct about
    quoting to be useful about existence.
    """
    out = []
    tokens = [tk.strip("'\"`") for tk in str(command or "").split()]
    in_git = False
    for i, token in enumerate(tokens):
        # A path inside a `git …` segment is a pathspec or a ref, answered by
        # git about its rules or history, never a file the command needs to
        # exist: `git check-attr merge -- vault/lists/example.jsonl` asks what
        # the attributes WOULD be. Flagged as a phantom at the first real lock
        # after this check was wired (metis-g139, 2026-09-19, list spec AC9).
        if token in ("&&", "||", ";", "|"):
            in_git = False
            continue
        if token == "git":
            in_git = True
            continue
        if in_git:
            continue
        # A redirect target is a file the command WRITES, so it cannot be
        # expected to exist before the command runs: `tropo-validate.py >
        # /tmp/seam-after.txt 2>&1` (f5790777 AC4) read as a phantom until
        # argus-a186 checked each baseline entry by hand, 2026-09-19.
        if token.startswith(">") or token[:1].isdigit() and token[1:2] == ">":
            continue
        prior = tokens[i - 1] if i else ""
        if prior in (">", ">>", "1>", "2>", "&>", "1>>", "2>>", "&>>"):
            continue
        # The redirect's sibling, missed when the redirect was cured: an output
        # option's value. `run_census_f0154b0493ed.py … --out
        # vault/tools/tests/fixtures/census_f0154b0493ed.json` read as a phantom
        # and tropo-verify refused AC22 (metis-g151, argus-a212, 2026-10-07,
        # f01580e85346).
        if prior in OUTPUT_OPTIONS:
            continue
        # An absolute path resolves against whichever MACHINE runs this check,
        # so its verdict differs by machine (a stray /tmp/after.txt from
        # 2026-09-15 made one "exist" here). It says nothing about the Studio;
        # it is not checked.
        if token.startswith("/"):
            continue
        if token.startswith("-"):
            continue
        # A slash alone does not make a path. Prose in an evidence line —
        # "origin/main)", "status/state", "archived_at/archived_by;",
        # "boards/metis/;" — all contain one, and all were reported as missing
        # files. A file reference in a command looks like a file: it ends in an
        # extension.
        if "/" in token and _FILE_TOKEN_RE.match(token):
            out.append(token)
            continue
        # A dotted token is a target ONLY if it actually resolves to a module
        # file. Flagging one that does not is how "1.91.0" — a version string —
        # became a PHANTOM-TARGET, and how `npm run test:qa` became a missing
        # file. This check earns the right to speak about path-shaped targets,
        # where it cannot be wrong about what the token meant; everything else
        # is left alone rather than guessed at.
        if "." in token and not token.endswith(".py"):
            prior = tokens[i - 1] if i else ""
            if prior in ("unittest", "pytest"):
                out.append(token)
    return out


def _cd_roots(command: str) -> List[str]:
    """Directories a command changes into before running.

    `python3 a.py && cd tropo-app && npx tsx tests/x.ts` names a real file that
    resolves under tropo-app/, not under the studio root. Ignoring the `cd`
    reported it missing — the file is right there.
    """
    tokens = str(command or "").split()
    return [tokens[i + 1] for i, tk in enumerate(tokens)
            if tk == "cd" and i + 1 < len(tokens)]


def _resolve_dotted(studio_root: Path, target: str,
                    command: str = "") -> Optional[tuple]:
    """(module file, the names after it) for a dotted selector, or None.

    Resolves by the longest MODULE PREFIX, from the studio root and from every
    directory the command `cd`s into first. The `cd` half was honoured for
    path tokens only, so `cd vault/tools && python3 -m unittest tests.test_x`
    reported a module that exists as a PHANTOM-TARGET (argus-a186, 2026-09-19,
    on f0152aba5a10 AC1, whose evidence records the command RUN and green): the
    fix for one shape, one line short of the other.
    """
    parts = target.split(".")
    for base in [studio_root] + [studio_root / d for d in _cd_roots(command)]:
        for cut in range(len(parts), 0, -1):
            candidate = base / (Path(*parts[:cut]).as_posix() + ".py")
            if candidate.exists():
                return candidate, parts[cut:]
    return None


def _resolve_target_path(studio_root: Path, target: str,
                         command: str = "") -> Optional[Path]:
    """The path a target resolves to, in either shape. The ONE resolution
    rule: `_resolves`, selector-vacuity and the name check all read it, so
    they cannot disagree about which file a criterion names."""
    if "/" in target:
        if (studio_root / target).exists():
            return studio_root / target
        for d in _cd_roots(command):
            if (studio_root / d / target).exists():
                return studio_root / d / target
        return None
    resolved = _resolve_dotted(studio_root, target, command)
    return resolved[0] if resolved else None


def _resolves(studio_root: Path, target: str, command: str = "") -> bool:
    """Does this target name a file that exists, in either shape?

    A path token resolves directly. A dotted selector resolves by its longest
    MODULE PREFIX: `vault.tools.tests.test_x.SomeClass.test_method` names a
    file only as far as `test_x`, and converting every dot to a slash yields a
    path nothing could ever have. The first fix here did exactly that and
    turned 134 false NO-TARGETs into 132 false PHANTOM-TARGETs — a different
    wrong answer, not a right one.
    """
    return _resolve_target_path(studio_root, target, command) is not None


#: A test CLASS a command hands to a test file's unittest.main: `Class` or
#: `Class.test_method`, CamelCase with at least one lower-case letter. The first
#: version accepted any identifier and read CLI subcommands (`tropo-lineage.py
#: retire`), prose after a command ("the", "in") and `HEAD` as test names: 37
#: false findings on its first whole-Studio run, measured before it shipped.
_TEST_NAME_RE = re.compile(r"^[A-Z](?=[A-Za-z0-9_]*[a-z])[A-Za-z0-9_]*(?:\.[A-Za-z_]\w*)?$")
#: Flags whose NEXT token is their value, not a test name.
_FLAGS_WITH_VALUE = {"-k", "-p", "-s", "-t", "--pattern", "--start-directory",
                     "--top-level-directory"}
_SHELL_BREAKS = {"&&", "||", ";", "|"}


def _requested_names(command: str, target: str, studio_root: Path) -> List[str]:
    """The class or function names a verify command asks unittest to load from `target`.

    Two shapes, both from the corpus. `python3 -m unittest mod.Class` puts the
    name after the module in the dotted selector. `python3 -B file.py Class -v`
    passes it as an argument after the file. `f015053eb8c7` named ten classes
    the second way, and nothing here looked past the file (f0150fa5a708):
    "the file exists" and "the file exists and defines what the command loads"
    printed alike.
    Only the first segment is returned: a method can be inherited from a base
    in another module, and a check that cannot see that must not guess.
    """
    names: List[str] = []
    if "/" not in target:
        resolved = _resolve_dotted(studio_root, target, command)
        if resolved and resolved[1]:
            names.append(resolved[1][0])
        return names
    # The file form is a TEST file's own unittest.main reading argv. Arguments
    # after any other script are its CLI (subcommands, uids, flags), never test
    # names, so only test_*.py files are read this way.
    if not Path(target).name.startswith("test_"):
        return names
    tokens = [tk.strip("'\"`") for tk in str(command or "").split()]
    try:
        start = tokens.index(target) + 1
    except ValueError:
        return names
    skip_next = False
    for token in tokens[start:]:
        if token in _SHELL_BREAKS:
            break
        if skip_next:
            skip_next = False
            continue
        if token.startswith("-"):
            skip_next = token in _FLAGS_WITH_VALUE
            continue
        if _TEST_NAME_RE.match(token):
            names.append(token.split(".")[0])
    return names


def _missing_names(path: Path, names: List[str]) -> Optional[List[str]]:
    """Which of `names` the file does not define at top level, or None if it cannot be read.

    Read with ast, never executed. "Defines" is generous on purpose: a class,
    a function, an import, or an assignment all count, because a test file may
    import a TestCase from elsewhere or build one, and a governance check that
    cries wolf teaches people to skip it. None means "could not tell", which
    must never read as "all present".
    """
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return None
    defined = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                defined.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    defined.add(t.id)
    return [n for n in names if n not in defined]

def _release_coupling(
    criterion: Dict[str, Any], studio_root: Path
) -> Optional[str]:
    """Is this criterion IMPOSSIBLE to verify at dev scope?

    THE SIGNAL IS THE VERIFY SIDE, NOT THE PROSE. The first version of this
    function matched release-artifact phrases anywhere in the criterion,
    including `behavior`, and its first run on real substrate produced a FALSE
    FINDING: 1a478c48 AC4 says "copy-pasteable in a bare shipped box", which is
    prose describing intent, while its verification is an automated dev-scope
    command that runs and passes today. A false finding in a governance check is
    worse than a missed one — it teaches people to skip the check — so the rule
    is now the narrow one that actually distinguishes the two cases.

    A criterion is release-coupled when BOTH hold:

      * it cannot be run at dev scope — the method is not automated, or the
        command names no target that resolves in this checkout; AND
      * its verification text names a release artifact.

    The retired 1a478c48 AC5 satisfied both (method: manual; "customer-shaped
    studio extracted from the v1.92 candidate"). AC4 satisfies neither, because
    it is automated and its target resolves. Prose alone never trips this.
    """
    verify = criterion.get("verify")
    if not isinstance(verify, dict):
        return None

    method = str(verify.get("method") or "").strip()
    command = str(verify.get("command") or "").strip()
    # Uses the same resolver as the existence check. It did not, and that
    # inconsistency alone produced a false RELEASE-COUPLED on cb194126: its
    # command is a dotted unittest selector, which resolves fine through
    # _resolves and not at all through a bare path join. Two functions in one
    # file disagreeing about whether a target resolves is this stream's own
    # defect, committed inside the tool built to catch it.
    runnable_here = method == "automated" and any(
        _resolves(studio_root, t, command) for t in _command_targets(command)
    )
    if runnable_here:
        return None

    lowered = " ".join(
        str(verify.get(k) or "") for k in ("command", "evidence")
    ).lower()
    for phrase in RELEASE_ARTIFACT_PHRASES:
        if phrase in lowered:
            return phrase
    return None


#: The declared marker for a criterion whose command tests what the spec itself
#: builds (dev-spec capsule v1.12 Rule 5; test-spec v1.6). One phrase, read here
#: and written by authors, so the rule and this instrument share one source.
FORM_VERIFIED_MARKER = "delivered by this spec; form verified, run at build"


def _authored_under_v112(fm: Dict[str, Any]) -> bool:
    """Is this spec held to the v1.12 run-or-mark rule? The capsule applies it to
    criteria authored at v1.12+, read from the spec's quoted `capsule_version`
    (the same stamp E3 reads). Older specs keep argus-a157's lock semantics: at
    lock, a target not built yet is the normal state."""
    match = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", str(fm.get("capsule_version") or "")) \
        if isinstance(fm.get("capsule_version"), str) else None
    return bool(match) and (int(match.group(1)), int(match.group(2))) >= (1, 12)


def phase_for_status(status: str) -> str:
    """The check a spec's own status calls for (f0150fa5a708 item 1).

    A locked spec gets the lock checks and a done spec the close checks. The
    default used to be close for both, so a whole-Studio run reported a locked
    spec's own future deliverables as phantoms and taught its reader to skip
    the line.
    """
    return AT_LOCK if str(status or "") == "locked" else AT_CLOSE


def check_spec(path: Path, studio_root: Path,
               at: Optional[str] = None,
               statuses: Optional[tuple] = ("locked", "done")) -> Optional[SpecReport]:
    """Inspect one dev-spec. `at` None means by the spec's own status.

    `statuses=None` inspects a spec in any status: the lock gesture calls it
    on a draft it is about to lock, which the whole-Studio scan never sees.
    """
    fm = _frontmatter(path)
    if fm is None or fm.get("type") != "dev-spec":
        return None
    if at is None:
        at = phase_for_status(fm.get("status"))
    v112 = _authored_under_v112(fm)
    # LOCKED **AND** DONE. Scoping to locked alone meant a spec dropped out of
    # this check the moment it closed — so the phantom-target class, which is
    # precisely a CLOSE-time question, could never be observed on a closed
    # spec. A `done` spec whose acceptance command names a deleted file is a
    # permanent false claim: the criterion reads as verified forever and the
    # command that would prove it cannot run.
    #
    # Found by watching the inspected count drop from 13 specs to 11 after
    # three closed, and asking where the other two went rather than reading the
    # smaller number as progress.
    if statuses is not None and str(fm.get("status") or "") not in statuses:
        return None

    report = SpecReport(uid=str(fm.get("uid") or path.stem),
                        title=str(fm.get("title") or "")[:70])
    criteria = fm.get("acceptance_criteria")
    if isinstance(criteria, str):
        # The oldest shape: the whole criteria set as one prose block. Not a
        # missing list — an unreadable one. Reporting it as "declares no
        # acceptance_criteria" was false on five real specs.
        report.unreadable_shape += 1
        return report
    if not isinstance(criteria, list):
        report.findings.append(
            Finding(report.uid, "-", "NO-CRITERIA",
                    "a locked dev-spec declares no acceptance_criteria list")
        )
        return report

    for criterion in criteria:
        if not isinstance(criterion, dict):
            # Older prose shape: a bare string, no verify block. Cannot be
            # inspected; counted so the report never overstates coverage.
            report.unreadable_shape += 1
            continue
        cid = str(criterion.get("id") or "?")
        report.criteria += 1
        verify = criterion.get("verify")
        if not isinstance(verify, dict):
            report.findings.append(
                Finding(report.uid, cid, "NO-VERIFY",
                        "criterion declares no verify block")
            )
            continue

        method = str(verify.get("method") or "").strip()
        command = str(verify.get("command") or "").strip()
        evidence = str(verify.get("evidence") or "")
        # AT LOCK, a criterion that says it tests what this spec builds is
        # judged on its word; one that does not say so claims it was run, so
        # what it names must already be there. AT CLOSE there is no exemption.
        # This is the marker the capsule rule and this tool share (v1.12). A
        # spec authored before v1.12 had no marker to write, so at lock it keeps
        # the original rule: nothing it names needs to exist yet.
        form_verified_at_lock = at == AT_LOCK and (
            FORM_VERIFIED_MARKER in evidence or not v112)

        if method == "automated":
            if not command and at == AT_CLOSE:
                report.findings.append(
                    Finding(report.uid, cid, "NO-COMMAND",
                            "automated criterion names no command")
                )
            targets = _command_targets(command)
            # NO IMPLICIT "no target" FINDING. A command with no path token is
            # not evidence of anything: `npm test`, `cd app && npm run test:qa`
            # and a dotted selector are all runnable and all path-free. The
            # first version emitted a finding for each, 134 of them, every one
            # false. What this check can be RIGHT about is a path-shaped target
            # that does not exist — so that is all it claims.
            for target in targets:
                if form_verified_at_lock:
                    continue  # built by this spec: its form was verified, it runs at build
                if _resolves(studio_root, target, command):
                    target_path = _resolve_target_path(studio_root, target, command)
                    requested = _requested_names(command, target, studio_root)
                    missing = (_missing_names(target_path, requested)
                               if requested and target_path is not None
                               and target_path.suffix == ".py" else [])
                    for name in missing or []:
                        report.findings.append(
                            Finding(
                                report.uid, cid, "PHANTOM-NAME",
                                f"asks unittest to load {name} from {target}, which "
                                f"defines no such class or function — the runner "
                                f"reports a loader error, which reads like a "
                                f"failing test rather than a missing one",
                            )
                        )
                    # The target EXISTS — but a -k selector that matches
                    # nothing in it still passes vacuously (Ran 0 tests, OK).
                    # At close, a criterion whose command executes nothing has
                    # not been verified, whatever the exit code said.
                    if target.endswith(".py") and _selector_is_vacuous(
                            command, target_path):  # the one resolution, cd roots included
                        report.findings.append(
                            Finding(
                                report.uid, cid, "SELECTOR-VACUOUS",
                                f"-k selector in the verify command matches no "
                                f"test in {target} — the runner reports "
                                f"'Ran 0 tests ... OK' and this criterion "
                                f"passes having executed nothing",
                            )
                        )
                    continue
                vacuous = any(v in command for v in VACUOUS_ON_MISSING)
                report.findings.append(
                    Finding(
                        report.uid, cid,
                        "PHANTOM-TARGET-SILENT" if vacuous else "PHANTOM-TARGET",
                        f"names {target}, which does not exist"
                        + (
                            " — and the runner reports success on a missing "
                            "path, so this criterion passes vacuously"
                            if vacuous else ""
                        ),
                    )
                )

        phrase = _release_coupling(criterion, studio_root)
        if phrase:
            report.findings.append(
                Finding(
                    report.uid, cid, "RELEASE-COUPLED",
                    f"is verified against {phrase!r} — an artifact that exists "
                    f"only after the release containing this spec. A dev-spec "
                    f"criterion must be verifiable at dev scope; re-home it as "
                    f"a ship criterion of the release plan",
                )
            )

    return report


def run(studio_root: Path, only_uid: Optional[str] = None,
        at: Optional[str] = None) -> List[SpecReport]:
    """`at` None: each spec by its own status (locked → lock, done → close)."""
    files = studio_root / "vault" / "files"
    if not files.is_dir():
        raise FileNotFoundError(f"no vault/files under {studio_root}")
    reports = []
    # `<slug>-<uid>.md` is the canonical filename shape since 2026-08-31; the
    # bare `<uid>.md` survives on older records. Resolve --uid against both, or
    # the check reports "0 spec(s) inspected" for every record minted since and
    # reads as clean (metis-g139, 2026-09-19: inspected 0 for a spec locked an
    # hour earlier; fixed in place under Self-Healing path 1).
    if only_uid:
        paths = sorted(p for p in files.glob(f"*{only_uid}.md")
                       if p.stem == only_uid or p.stem.endswith(f"-{only_uid}"))
    else:
        paths = sorted(files.glob("*.md"))
    for path in paths:
        if not path.is_file():
            continue
        report = check_spec(path, studio_root, at)
        if report is not None:
            reports.append(report)
    return reports


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--studio-root", default=str(STUDIO_ROOT))
    parser.add_argument("--uid", help="check one spec by uid")
    parser.add_argument("--at", choices=list(PHASES), default=None,
                        help="default: by each spec's status (locked -> lock, done -> "
                             "close). lock: a criterion whose evidence carries the "
                             f"marker '{FORM_VERIFIED_MARKER}' is judged on its form "
                             "and may name what is not built yet; every other "
                             "criterion's targets must exist. close: everything, "
                             "no exemption.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.studio_root).resolve()
    try:
        reports = run(root, args.uid, args.at)
    except FileNotFoundError as exc:
        print(f"[MISUSE] {exc}", file=sys.stderr)
        return EXIT_MISUSE
    except Exception as exc:  # noqa: BLE001 — could not reach an answer
        print(f"[OPERATIONAL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_OPERATIONAL

    findings = [f for r in reports for f in r.findings]

    if args.json:
        print(json.dumps({
            "specs_checked": len(reports),
            "criteria_checked": sum(r.criteria for r in reports),
            "findings": [
                {"uid": f.uid, "criterion": f.criterion, "kind": f.kind,
                 "detail": f.detail}
                for f in findings
            ],
        }, indent=2))
        return EXIT_FINDINGS if findings else EXIT_OK

    unreadable = sum(r.unreadable_shape for r in reports)
    print(f"--- locked dev-spec verifiability: {len(reports)} spec(s), "
          f"{sum(r.criteria for r in reports)} criteria inspected ---")
    if unreadable:
        # Never print "clean" over criteria this tool cannot read. Coverage it
        # does not have is the one thing a governance check must not imply.
        blind = [r for r in reports if r.unreadable_shape]
        print(f"[NOT INSPECTED] {unreadable} criteria across {len(blind)} spec(s) "
              f"are authored in the older prose shape (a bare list of strings, "
              f"no verify block) and cannot be checked: "
              + ", ".join(f"{r.uid}({r.unreadable_shape})" for r in blind))
    if not findings:
        print("clean over what was inspected — every criterion inspected names a "
              "target that exists, and none is verified by an artifact of its "
              "own release")
        return EXIT_OK
    for finding in findings:
        print(finding.render())
    print(f"\n{len(findings)} finding(s)")
    return EXIT_FINDINGS


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
