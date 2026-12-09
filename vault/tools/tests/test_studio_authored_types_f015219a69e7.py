#!/usr/bin/env python3
"""f015219a69e7 (Studio-authored record types), build steps 1 and 2: the shared resolver.
Steps 3 and 4 (builder B): the draft gate, the plant path, the basename rule, the front
door and the refusal text (DraftsDoNotMint, DraftPlantTestRuns, FrontDoorScaffoldsADraft,
the refusal half of SayItAndSayHow, and AC1 (c) measured against its own baseline).
Steps 5 and 6 (builder C): the eligibility report (EligibilityIsReportedOnEvidence), the
sequence the capsule advertises end to end and a bad capsule's recovery
(ScaffoldFillPlantLockMint), with the correction that keeps a locked Studio capsule's
row-level problem local to it.
Talos T110 builder S1 (f015a39b7c1d, absorbed by Argus A211 on 2026-10-07): the fresh
scaffold is indexed at once. `tropo-rebuild-index.py --only` reaches a capsule under
vault/capsules, the front door calls that refresh itself, and no test here runs a full
index rebuild before check-one reads a fresh scaffold (Metis G151's witness, review 342).

One resolver, `lib/template_leg.capsule_path_for_type`, finds the capsule that
governs a type for every caller: the registry generator, the mint, check-one, the
validator, and the three readers that used to derive a type from a capsule
filename (the two lifecycle loaders and the pipeline runtime's enum reader). A
Studio's own types live under the Studio's own prefix (`<prefix>-<type>.capsule.md`,
declaring `name: <type>`); `tropo-<type>.capsule.md` is Tropo's.

Each test class is named exactly as its criterion's verify command names it.
Every scenario runs the REAL tools: the registry generator, `tropo-mint-id.py`,
`tropo-check-one.py` and `tropo-validate.py` as subprocesses against scratch
Studios built under the temp directory; nothing here imitates a caller.

THE AC1 BASELINE IS MEASURED, NOT COUNTED. `fixtures/studio_types_f015219a69e7/`
holds the registry exactly as the PRE-CHANGE generator wrote it at main 968d9a581, with
its provenance (commit, command, row count, sha256). The comparison never needs
git history, so it runs the same in a box; a missing or altered baseline FAILS by
name, it is never skipped.

CONTROLS. `python3 -B vault/tools/tests/test_studio_authored_types_f015219a69e7.py
--control <name>` copies the tools, the capsules and `.tropo/scripts` to a
temporary tree, proves the criterion's class green there UNMUTATED, applies the
control's edit(s) (each anchor asserted to occur exactly once), and runs the class
again. It exits 1 (CAUGHT) only when the class goes red BY ASSERTION and the
failure text names the mechanism the control removes. A control that stays green
(MISSED), does not apply, has a red baseline, or errors instead of asserting (VOID)
exits 0, so a verifier expecting a failure is never satisfied by a broken control.
The real files are never edited: the copy is removed on every exit, SIGTERM
included, and the original's sha256 is re-read afterwards. `--list-controls`
names them.

Run with PYTHONPATH unset, or exactly as an AC command writes it.
"""
from __future__ import annotations

import os
import sys
import tempfile

# Tool-call-log isolation: a direct run of this file (an AC command, a control)
# does not import tests/__init__.py, so it is done here too.
if not os.environ.get("TROPO_TELEMETRY_ROOT"):
    os.environ["TROPO_TELEMETRY_ROOT"] = tempfile.mkdtemp(prefix="tropo-tests-telemetry-")
os.environ["TROPO_ORIGIN"] = "test"

import difflib  # noqa: E402
import functools  # noqa: E402
import hashlib  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import sqlite3  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
if str(TOOLS) in sys.path:
    sys.path.remove(str(TOOLS))
sys.path.insert(0, str(TOOLS))

from lib import template_leg  # noqa: E402
from lib import governed_path as gp  # noqa: E402

FIXTURES = TESTS / "fixtures" / "studio_types_f015219a69e7"
BASELINE = FIXTURES / "mint-registry-968d9a581.json"
PROVENANCE = FIXTURES / "mint-registry-968d9a581.provenance.json"
BASE_COMMIT = "968d9a5818ba3201b32223fa51c71f01a49a41b6"

#: The top-level source text before this change, and the text that describes the
#: discovery the generator now performs (AC1 (d)).
OLD_SOURCE = "vault/capsules/tropo-*.capsule.md frontmatter"
NEW_SOURCE = "vault/capsules/*.capsule.md frontmatter"

#: The four registry differences AC1 allows, and the ones this step may show.
#: (a) the capsule-definition row, (b) Studio-prefixed rows, (c) a mint_blocked
#: key, (d) the top-level source text. (a) is builder D's and (c) builder B's: a
#: later step widens OBSERVED_AT_THIS_STEP when it adds its own, never ALLOWED.
#: Builder D has landed (a): the capsule-definition capsule now declares its binding.
#: Builder B's draft gate is (c), and it is NOT in OBSERVED_AT_THIS_STEP on purpose:
#: no shipped draft or retired capsule declares a mint mode, so the real tree and
#: the shipped capsules can never show it. (c) is observed against its own measured
#: baseline instead (`gate-studio/`, test_the_draft_gate_moves_a_measured_registry_only_by_c).
#: (e) a Tropo capsule AMENDED after the baseline was measured (Argus A215's ruling on f015f64867df,
#: 9 October 2026; the person and company capsules went 1.0 to 1.1): its row is excused ONLY in
#: `capsule_sha256` and `capsule_version`, its new sha is the capsule file's own, and every other key
#: still equals the baseline. A capsule unchanged since the baseline is not excused: its row stays
#: byte-identical. (e) is allowed and never required (a tree with no amended capsule shows none), so
#: the two sets the tests compare exactly leave it out.
#: (f) a template amended after the baseline (Argus A221's ruling on f0157a7fe3de,
#: 1 December 2026): only `mint_template_sha256` and its referencing `capsule_sha256`
#: may move. Both hashes must match the actual files, and the owning capsule must
#: declare that same template path and checksum. Every other row key stays equal.
#: Like (e), (f) is optional; the historical baseline is never re-measured.
ALLOWED_DELTAS = frozenset("abcdef")
OBSERVED_AT_THIS_STEP = frozenset("abd")
AMENDED_SINCE_BASELINE = frozenset("ef")
AMENDMENT_KEYS = ("capsule_sha256", "capsule_version")
TEMPLATE_AMENDMENT_KEYS = ("mint_template_sha256", "capsule_sha256")

ENFORCED_FROM = "2026-01-01"
CREATED = "2026-10-01"
PRINCIPAL = "mike"

#: The capsule-of-capsules and its draft scaffold (builder D), and the snapshot of
#: the capsule that the amendment is compared against: version 1.2 as it stands on main
#: (ERM B2 landed its amendment first, so this one is 1.3). The version 1.1 snapshot is
#: kept in the fixtures directory, unchanged, and no longer read.
CAPSULE_REL = "vault/capsules/tropo-capsule-definition.capsule.md"
TEMPLATE_REL = "vault/capsules/templates/capsule-definition.template.md"
CAPSULE_BASE = FIXTURES / "capsule-definition-1.2-968d9a581.txt"
CAPSULE_BASE_PROVENANCE = FIXTURES / "capsule-definition-1.2-968d9a581.provenance.json"


# ------------------------------------------------------------------ helpers ---

def clean_env() -> dict:
    """The tools' own environment: no inherited PYTHONPATH, no git redirection."""
    env = {k: v for k, v in os.environ.items()
           if k != "PYTHONPATH" and not k.startswith("GIT_")}
    env.update(PYTHONHASHSEED="0", TROPO_ORIGIN="test",
               TROPO_TELEMETRY_ROOT=os.environ["TROPO_TELEMETRY_ROOT"])
    return env


def run_tool(tools: Path, script: str, *args: str, cwd: Path | None = None):
    return subprocess.run(
        [sys.executable, "-B", str(tools / script), *args],
        cwd=str(cwd or ROOT), env=clean_env(), capture_output=True, text=True,
        timeout=900,
    )


def as_assertion(test):
    """An exception inside a scenario is a FAILURE with its reason, not an ERROR.

    A control is CAUGHT only by assertion; a mutation that makes a library call
    raise must read as the scenario failing, with the exception named."""
    @functools.wraps(test)
    def wrapper(self, *args, **kwargs):
        try:
            return test(self, *args, **kwargs)
        except (AssertionError, unittest.SkipTest):
            raise
        except Exception as exc:  # noqa: BLE001 -- converted, named, never swallowed
            self.fail(f"{test.__name__} raised {type(exc).__name__}: {exc}")
    return wrapper


def _uid_for(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def quoted(text: str, tail: int = 1500) -> str:
    """Tool output inside a failure message, each line indented (builder B): a line of
    it that opens with `ERROR:` must never read as a unittest ERROR to the control
    driver, which counts `^ERROR:` lines as errors."""
    text = (text or "").strip()[-tail:]
    return "\n" + "\n".join("    | " + line for line in text.splitlines())


def template_text(type_name: str, section: str) -> str:
    """A companion scaffold: the five mandatory tokens and one REQUIRED section."""
    return (
        "---\n"
        "uid: '<<MINT:uid>>'\n"
        f"type: {type_name}\n"
        "status: active\n"
        "owner: <<MINT:author>>\n"
        "created: '<<MINT:date>>'\n"
        "modified: '<<MINT:date>>'\n"
        "created_by_activation_uid: <<MINT:activation_uid>>\n"
        "capsule_version: '<<MINT:capsule_version>>'\n"
        "---\n\n"
        f"# {type_name} record\n\n"
        f"## {section}\n\n"
        f"<!-- REQUIRED: the {section.lower()} this record is about -->\n"
    )


def section_lines(output: str, heading_prefix: str) -> list[str]:
    """The lines of one `--- Heading ---` section of a validator run."""
    lines, inside = [], False
    for line in output.splitlines():
        if line.startswith("--- "):
            if inside:
                break
            inside = line.startswith("--- " + heading_prefix)
            continue
        if inside:
            lines.append(line.strip())
    return lines


class Studio:
    """A scratch Studio under the temp directory.

    `real_capsules` copies every shipped capsule and companion template, so the
    registry it generates is comparable row for row with the measured baseline.
    `with_tools` copies the tools a CLI mint needs beside it (tropo-mint-id.py
    resolves its Studio from its own location)."""

    def __init__(self, label: str, *, real_capsules: bool = False, with_tools: bool = False,
                 name: str | None = None, extra_tools: tuple = ()):
        self._base = Path(tempfile.mkdtemp(prefix=f"studio-types-{label}-")).resolve()
        # `name` gives the Studio folder a name of its own (genesis defaults the
        # identity manifest's entity_name to the folder name: builder B, AC5).
        self.root = self._base / name if name is not None else self._base
        self.root.mkdir(exist_ok=True)
        (self.root / ".tropo").mkdir()
        (self.root / "vault" / "files").mkdir(parents=True)
        self.capsules = self.root / "vault" / "capsules"
        if real_capsules:
            shutil.copytree(ROOT / "vault" / "capsules", self.capsules)
        else:
            (self.capsules / "templates").mkdir(parents=True)
            # The capsule-of-capsules declares the generic verifier's grades.
            shutil.copy2(ROOT / "vault" / "capsules" / template_leg.CAPSULE_DEFINITION_CAPSULE,
                         self.capsules / template_leg.CAPSULE_DEFINITION_CAPSULE)
            # Once it declares a mint binding it travels with its companion template
            # (the registry refuses a binding whose template is missing).
            companion = ROOT / TEMPLATE_REL
            if companion.is_file():
                shutil.copy2(companion, self.capsules / "templates" / companion.name)
        self.rows: list[dict] = []
        self.tools = TOOLS
        if not with_tools:
            # A hand-written index for the validator and check-one; a Studio with
            # its own tools builds a real one (rebuild_index) instead.
            self._write_index()
        if with_tools:
            self.tools = self.root / "vault" / "tools"
            self.tools.mkdir()
            for tool in ("tropo-rebuild-index.py", "tropo-generate-relations-header.py",
                         "tropo-navblock-strip.py", "tropo-generate-mint-registry.py",
                         "tropo-mint-id.py", "tropo-check-one.py", *extra_tools):
                shutil.copy2(TOOLS / tool, self.tools / tool)
            shutil.copytree(TOOLS / "lib", self.tools / "lib",
                            ignore=shutil.ignore_patterns("__pycache__"))

    def close(self) -> None:
        shutil.rmtree(self._base, ignore_errors=True)

    # -- authoring -------------------------------------------------------------
    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_capsule(self, name: str, *, prefix: str = "acme", status: str = "locked",
                    mode: str = "human", section: str = "Customer", declare_name: bool = True,
                    locked_by: str | None = PRINCIPAL, locked_at: str | None = "2026-10-02",
                    version: str = "1.0", extra: str = "", embedded: bool = False,
                    filename: str | None = None) -> Path:
        """A capsule for `name`. prefix 'tropo' writes Tropo's spelling; any other
        prefix is a Studio's. mode 'human' binds a companion template; embedded=True
        carries the scaffold as a §Template leg instead (a disabled type)."""
        fname = filename or f"{prefix}-{name}.capsule.md"
        lines = ["---", f"uid: '{_uid_for(fname)}'"]
        if declare_name:
            lines.append(f"name: {name}")
        lines += ["type: capsule-definition", "extends: core", f"version: '{version}'",
                  f"status: {status}"]
        if locked_by is not None:
            lines.append(f"locked_by: {locked_by}")
        if locked_at is not None:
            lines.append(f"locked_at: '{locked_at}'")
        lines.append(f"template_enforced_from: '{ENFORCED_FROM}'")
        if mode != "disabled":
            template_rel = f"vault/capsules/templates/{prefix}-{name}.template.md"
            raw = self.write(template_rel, template_text(name, section)).read_bytes()
            lines += [f"mint_mode: {mode}",
                      f"mint_template: {template_rel}",
                      "mint_template_version: '1.0'",
                      f"mint_template_sha256: {hashlib.sha256(raw).hexdigest()}",
                      "mint_output_home: vault/files"]
        if extra:
            lines.append(extra.rstrip("\n"))
        lines.append("---")
        body = f"\n# {name} capsule ({prefix})\n"
        if embedded:
            body += ("\n## §Template\n\n~~~markdown\n" + template_text(name, section) + "~~~\n")
        return self.write(f"vault/capsules/{fname}", "\n".join(lines) + "\n" + body)

    def set_status(self, capsule: Path, status: str) -> None:
        text = capsule.read_text(encoding="utf-8")
        new = re.sub(r"^status: \S+$", f"status: {status}", text, count=1, flags=re.MULTILINE)
        assert new != text, f"no status line in {capsule.name}"
        capsule.write_text(new, encoding="utf-8")

    def add_record(self, uid: str, type_name: str, *, sections=("Customer",),
                   placeholder_in: str | None = None, status: str = "active",
                   version: str = "1.0") -> Path:
        text = ("---\n"
                f"uid: '{uid}'\n"
                f"type: {type_name}\n"
                f"status: {status}\n"
                "state: active\n"
                "owner: probe\n"
                f"created: '{CREATED}'\n"
                f"modified: '{CREATED}'\n"
                "created_by_activation_uid: null\n"
                f"capsule_version: '{version}'\n"
                "---\n\n"
                f"# {type_name} {uid}\n")
        for heading in sections:
            text += f"\n## {heading}\n\nWritten in full.\n"
        if placeholder_in:
            text += f"\n## {placeholder_in}\n\n<!-- REQUIRED: still to write -->\n"
        path = self.write(f"vault/files/{uid}.md", text)
        self.rows.append({"uid": uid, "type": type_name, "title": f"{type_name} {uid}",
                          "path": f"vault/files/{uid}.md", "status": status, "state": "active",
                          "created": CREATED, "capsule_version": version})
        self._write_index()
        return path

    def add_principal(self, name: str = PRINCIPAL, uid: str = "abcdef01") -> Path:
        """This Studio's human principal, as the identity resolver reads one."""
        return self.write(f"vault/files/{uid}.md",
                          f"---\nuid: '{uid}'\ntype: principal\nname: {name}\n"
                          "principal_class: human\nstatus: active\n---\n\n# principal\n")

    def _write_index(self) -> None:
        (self.root / "vault" / "00-index.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in self.rows), encoding="utf-8")
        (self.root / "vault" / "00-archive-index.jsonl").write_text("", encoding="utf-8")

    # -- the real callers --------------------------------------------------------
    def generate(self, *args: str):
        return run_tool(self.tools, "tropo-generate-mint-registry.py", "--vault-path",
                        str(self.root), *args, cwd=self.root)

    def registry(self) -> dict:
        return json.loads((self.capsules / "mint-registry.json").read_text(encoding="utf-8"))

    def check_one(self, uid: str):
        return run_tool(self.tools, "tropo-check-one.py", uid, "--vault-path", str(self.root),
                        cwd=self.root)

    def validate(self) -> str:
        # Always the validator beside this test: it imports .tropo/scripts from its own root.
        done = run_tool(TOOLS, "tropo-validate.py",
                        "--vault-path", str(self.root), "--no-emit", cwd=self.root)
        return done.stdout + "\n[stderr]\n" + done.stderr

    def mint(self, *args: str):
        return run_tool(self.tools, "tropo-mint-id.py", *args, cwd=self.root)

    def rebuild_index(self):
        return run_tool(self.tools, "tropo-rebuild-index.py", "--apply", "--skip-rehydrate",
                        "--vault-path", str(self.root), cwd=self.root)


def registry_rows(registry: dict) -> dict:
    return {row["type"]: row for row in registry["types"]}


def row_bytes(row: dict | None) -> str:
    """A row as the generator serializes it (indent 2, sorted keys)."""
    return json.dumps(row, indent=2, sort_keys=True)


def _capsule_frontmatter(root: Path, rel: str) -> dict:
    import yaml
    text = (root / rel).read_text(encoding="utf-8")
    return yaml.safe_load(text[4:text.find("\n---", 4)]) or {}


def _capsule_amended_since_baseline(old: dict, new: dict, root: Path) -> bool:
    """AC1 (e): True only when the row's capsule file differs from the baseline's `capsule_sha256`,
    the row's new sha is that file's own, the row's new `capsule_version` is the version in that file's
    own front matter (Argus A215's amendment of his ruling, after Metis G153's probe: a row carrying
    version 9.9 beside the right sha was excused), and the row moved in `capsule_sha256` and
    `capsule_version` and in no other key."""
    path = root / str(old.get("capsule_path", ""))
    if not path.is_file():
        return False
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if old.get("capsule_sha256") == actual:
        return False
    if new.get("capsule_sha256") != actual:
        return False
    fm = _capsule_frontmatter(root, str(old["capsule_path"]))
    if not isinstance(fm, dict) or new.get("capsule_version") != str(fm.get("version", "")):
        return False
    return {k: v for k, v in old.items() if k not in AMENDMENT_KEYS} == \
        {k: v for k, v in new.items() if k not in AMENDMENT_KEYS}


def _template_amended_since_baseline(old: dict, new: dict, root: Path) -> bool:
    """AC1 (f): excuse only a changed template and its correctly referencing capsule."""
    if {k: v for k, v in old.items() if k not in TEMPLATE_AMENDMENT_KEYS} != \
            {k: v for k, v in new.items() if k not in TEMPLATE_AMENDMENT_KEYS}:
        return False
    template = root / str(old.get("mint_template", ""))
    capsule = root / str(old.get("capsule_path", ""))
    if not template.is_file() or not capsule.is_file():
        return False
    actual_template = hashlib.sha256(template.read_bytes()).hexdigest()
    if old.get("mint_template_sha256") == actual_template or new.get("mint_template_sha256") != actual_template:
        return False
    if new.get("capsule_sha256") != hashlib.sha256(capsule.read_bytes()).hexdigest():
        return False
    fm = _capsule_frontmatter(root, str(old["capsule_path"]))
    return (isinstance(fm, dict) and fm.get("mint_template") == old.get("mint_template")
            and fm.get("mint_template_sha256") == actual_template)


def _both_amended_since_baseline(old: dict, new: dict, root: Path) -> bool:
    """(e) and (f) on one row: a template amendment and a version bump together. Each half is judged by its own
    rule, on the row as it would read had only that half moved."""
    only_template = dict(new, capsule_version=old.get("capsule_version"))
    only_capsule = dict(new, mint_template_sha256=old.get("mint_template_sha256"))
    return (new.get("capsule_version") != old.get("capsule_version")
            and _template_amended_since_baseline(old, only_template, root)
            and _capsule_amended_since_baseline(old, only_capsule, root))


def classify_registry_delta(baseline: dict, current: dict, root: Path) -> tuple[set, list]:
    """Sort every difference between two registries into AC1's (a)..(f), or name it.

    Returns (observed letters, problems). A problem is a difference AC1 does not
    allow: a changed existing row, a vanished row, a new Tropo row, a changed
    top-level key other than `source`."""
    observed: set = set()
    problems: list = []
    for key in sorted(set(baseline) | set(current)):
        if key == "types" or baseline.get(key) == current.get(key):
            continue
        if key == "source":
            observed.add("d")
        else:
            problems.append(f"top-level {key!r} changed: {baseline.get(key)!r} -> {current.get(key)!r}")
    before, after = registry_rows(baseline), registry_rows(current)
    binding = set(template_leg.MINT_BINDING_FIELDS)
    for type_name in sorted(set(before) | set(after)):
        old, new = before.get(type_name), after.get(type_name)
        if row_bytes(old) == row_bytes(new):
            continue
        if type_name == "capsule-definition":
            if new is not None and new.get("mint_mode") == "human" and binding <= set(new):
                observed.add("a")
            else:
                problems.append(f"capsule-definition row changed but is not human with its binding: {new!r}")
            continue
        if new is not None and not str(new.get("capsule_path", "")).startswith("vault/capsules/tropo-"):
            observed.add("b")
            continue
        if old is None:
            problems.append(f"a new row for {type_name!r} comes from a Tropo capsule: {new!r}")
            continue
        if new is None:
            problems.append(f"the row for {type_name!r} disappeared")
            continue
        if _capsule_amended_since_baseline(old, new, root):
            observed.add("e")
            continue
        if _template_amended_since_baseline(old, new, root):
            observed.add("f")
            continue
        if _both_amended_since_baseline(old, new, root):
            observed.update("ef")
            continue
        if "mint_blocked" in new:
            core = {k: v for k, v in new.items() if k != "mint_blocked"}
            gated = {k: v for k, v in old.items() if k not in binding}
            gated["mint_mode"] = "disabled"
            fm = _capsule_frontmatter(root, new["capsule_path"])
            declared = fm.get("mint_mode", "disabled")
            if (core == old or core == gated) and declared != "disabled" \
                    and str(fm.get("status")) not in ("locked", "active"):
                observed.add("c")
                continue
            problems.append(f"{type_name}: mint_blocked on a row whose capsule declares mode "
                            f"{declared!r} at status {fm.get('status')!r} (AC1 (c) does not allow it)")
            continue
        problems.append(f"the existing row for {type_name!r} is not byte-identical:\n"
                        f"  baseline {row_bytes(old)}\n  now      {row_bytes(new)}")
    return observed, problems


#: Tropo's `case`, as it might arrive in an upgrade: an Incident section, its own
#: status vocabulary, a lifecycle machine and pairing. Incompatible on purpose with
#: the Studio's `case` (a Customer section, records at status active).
TROPO_CASE_LIFECYCLE = """lifecycle_machine:
  field: status
  optional: false
  states:
    - {value: open, label: Open, terminal: false}
    - {value: investigating, label: Investigating, terminal: false}
    - {value: closed, label: Closed, terminal: true}
  moves:
    - move_id: investigate
      from: open
      to: investigating
      label: Investigate
      direction: forward
      confirm: false
      resolution: null
      gate: null
      warning: null
      principal_only: false
      legacy_default: false
    - move_id: close
      from: investigating
      to: closed
      label: Close
      direction: forward
      confirm: false
      resolution: null
      gate: null
      warning: null
      principal_only: false
      legacy_default: false
lifecycle_pairing:
  archived_state_allowed_statuses: [closed]
meta_status_rollup:
  to-do: [open]
  in-progress: [investigating]
  done: [closed]
enforced_enums:
  status:
    - open
    - investigating
    - closed"""
TROPO_CASE_STATUSES = {"open", "investigating", "closed"}
#: Two local records that satisfy the Studio's capsule and fail Tropo's, and one
#: that satisfies both.
LOCAL_FAILS_TROPO = ("e1e1e1e1", "e2e2e2e2")
LOCAL_PASSES_BOTH = "e3e3e3e3"


def plant_local_case(studio: "Studio", *, status: str = "locked", lifecycle: bool = False) -> Path:
    """The Studio's own locked `case` type and its records."""
    capsule = studio.add_capsule("case", section="Customer", status=status,
                                 extra=TROPO_CASE_LIFECYCLE if lifecycle else "")
    for uid in LOCAL_FAILS_TROPO:
        studio.add_record(uid, "case")
    studio.add_record(LOCAL_PASSES_BOTH, "case", sections=("Customer", "Incident"), status="open")
    return capsule


def arrive_tropo_case(studio: "Studio", *, status: str = "locked") -> Path:
    """Tropo ships `tropo-case` (an upgrade lands it beside the Studio's)."""
    return studio.add_capsule("case", prefix="tropo", section="Incident", status=status,
                              locked_by=None, locked_at=None, extra=TROPO_CASE_LIFECYCLE)


_RUNTIME = None


def runtime_module():
    """The pipeline runtime (9e7003b1.py), the third reader AC6 names."""
    global _RUNTIME
    if _RUNTIME is None:
        spec = importlib.util.spec_from_file_location("studio_types_pipeline_runtime",
                                                      TOOLS / "9e7003b1.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _RUNTIME = module
    return _RUNTIME


def enum_reader(root: Path, type_name: str, uid: str = "e1e1e1e1", status: str = "active"):
    """(the status enum the runtime enforces for the type, the warnings it gives a
    write of `status`), read by the REAL functions with the runtime's root pointed
    at the scratch Studio."""
    runtime = runtime_module()
    saved = runtime.VAULT_ROOT
    runtime.VAULT_ROOT = root
    runtime._STATUS_ENUM_CACHE.clear()
    try:
        allowed = set(runtime.capsule_status_enum(type_name))
        warnings = runtime.warn_on_out_of_vocabulary_status(uid, {"type": type_name, "status": status})
        return allowed, warnings
    finally:
        runtime.VAULT_ROOT = saved
        runtime._STATUS_ENUM_CACHE.clear()


def lifecycle_view(root: Path) -> tuple[dict, dict]:
    """{type: capsule filename} as each lifecycle loader registered it."""
    from lib import lifecycle_machine, lifecycle_pairing
    pairings = lifecycle_pairing.load_lifecycle_pairings(root)
    machines = lifecycle_machine.load_lifecycle_machines(root)
    return ({name: p.capsule_path.name for name, p in pairings.items()},
            {m.type_name: m.capsule_path.name for m in machines})


def record_lines(output: str, uids) -> list[str]:
    """Every finding line of a validator run that names one of these records."""
    return sorted(line.strip() for line in output.splitlines()
                  if line.strip().startswith("[") and any(uid in line for uid in uids))


def tree_bytes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


STUDIO_SECTION = "Studio-Authored Capsules"


def load_baseline(case: unittest.TestCase) -> dict:
    """The measured baseline, or a FAILURE naming what is missing. Never a skip."""
    if not BASELINE.is_file() or not PROVENANCE.is_file():
        case.fail(f"AC1 baseline missing: {BASELINE.relative_to(ROOT)} and its provenance "
                  f"{PROVENANCE.relative_to(ROOT)} must both be committed; re-measure with the "
                  "command the provenance file names")
    raw = BASELINE.read_bytes()
    provenance = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    case.assertEqual(hashlib.sha256(raw).hexdigest(), provenance.get("sha256"),
                     "the AC1 baseline's bytes do not match the sha256 its provenance recorded")
    return json.loads(raw.decode("utf-8"))


#: Builder B. The draft gate's own measured baseline: eight frozen Tropo capsules at
#: every status the gate reads (a draft, a retired and a status-less capsule that
#: declare a mode; a locked and an active one that mint; a draft and a retired one
#: that declare none), and the registry the generator BEFORE the gate wrote for them.
GATE_STUDIO = FIXTURES / "gate-studio"
GATE_BASELINE = GATE_STUDIO / "mint-registry-ae57e7b42.json"
GATE_PROVENANCE = GATE_STUDIO / "mint-registry-ae57e7b42.provenance.json"


def load_gate_baseline(case: unittest.TestCase) -> dict:
    """The gate's measured baseline, or a FAILURE naming what is missing. Never a skip."""
    if not GATE_BASELINE.is_file() or not GATE_PROVENANCE.is_file():
        case.fail(f"the draft gate's baseline is missing: {GATE_BASELINE.relative_to(ROOT)} and its "
                  f"provenance {GATE_PROVENANCE.relative_to(ROOT)} must both be committed")
    raw = GATE_BASELINE.read_bytes()
    provenance = json.loads(GATE_PROVENANCE.read_text(encoding="utf-8"))
    case.assertEqual(hashlib.sha256(raw).hexdigest(), provenance.get("sha256"),
                     "the gate baseline's bytes do not match the sha256 its provenance recorded")
    return json.loads(raw.decode("utf-8"))


def gate_studio(case: unittest.TestCase) -> "Studio":
    """The Studio the gate baseline was measured in: exactly the fixture's capsules."""
    studio = Studio("gate")
    case.addCleanup(studio.close)
    for path in [*studio.capsules.glob("*.capsule.md"), *(studio.capsules / "templates").glob("*.md")]:
        path.unlink()
    for source in sorted(GATE_STUDIO.glob("*.capsule.txt")):
        shutil.copyfile(source, studio.capsules / (source.name[:-len(".capsule.txt")] + ".capsule.md"))
    for source in sorted(GATE_STUDIO.glob("*.template.txt")):
        shutil.copyfile(source, studio.capsules / "templates"
                        / (source.name[:-len(".template.txt")] + ".template.md"))
    return studio


# ===================================================== AC1 ======================

class StudioPrefixedCapsuleIsFound(unittest.TestCase):
    """AC1: a Studio-prefixed capsule is found, and nothing existing moves."""

    @as_assertion
    def test_the_measured_baseline_is_committed_with_its_provenance(self):
        baseline = load_baseline(self)
        provenance = json.loads(PROVENANCE.read_text(encoding="utf-8"))
        self.assertEqual(provenance.get("measured_at_commit"), BASE_COMMIT)
        self.assertIn("tropo-generate-mint-registry.py", provenance.get("command", ""))
        self.assertEqual(provenance.get("row_count"), len(baseline["types"]),
                         "the provenance row count is not the baseline's")
        self.assertEqual(baseline.get("source"), OLD_SOURCE,
                         "the baseline is not the pre-change generator's output")

    @as_assertion
    def test_the_real_tree_moves_nothing_existing(self):
        baseline = load_baseline(self)
        out = Path(tempfile.mkdtemp(prefix="studio-types-real-")) / "mint-registry.json"
        self.addCleanup(shutil.rmtree, out.parent, True)
        done = run_tool(TOOLS, "tropo-generate-mint-registry.py", "--vault-path", str(ROOT),
                        "--output", str(out))
        self.assertEqual(done.returncode, 0, f"the generator refused the source tree: {done.stderr}")
        current = json.loads(out.read_text(encoding="utf-8"))
        observed, problems = classify_registry_delta(baseline, current, ROOT)
        self.assertEqual(problems, [], "the regenerated registry moved an existing row")
        self.assertLessEqual(observed, ALLOWED_DELTAS)
        self.assertLessEqual(observed - AMENDED_SINCE_BASELINE, OBSERVED_AT_THIS_STEP,
                             f"differences {sorted(observed)} beyond this step's {sorted(OBSERVED_AT_THIS_STEP)}")
        self.assertIn("d", observed,
                      "the registry's top-level source does not describe the discovery performed "
                      f"(still {current.get('source')!r})")
        self.assertIn("a", observed,
                      "the capsule-definition row is not human with its binding (AC1 (a)): the "
                      "capsule does not declare the front door's binding")
        # The ten draft and retired capsules that declare no mode are named here, not
        # counted: they must come through byte for byte.
        quiet = []
        for row in baseline["types"]:
            fm = _capsule_frontmatter(ROOT, row["capsule_path"])
            if str(fm.get("status")) in ("draft", "retired"):
                quiet.append(row["type"])
                self.assertEqual(row_bytes(row), row_bytes(registry_rows(current).get(row["type"])),
                                 f"{row['type']} ({fm.get('status')}) is not byte-identical")
        self.assertTrue(quiet, "no draft or retired capsule found to compare")

    @as_assertion
    def test_the_source_metadata_describes_the_discovery_performed(self):
        studio = Studio("source")
        self.addCleanup(studio.close)
        studio.add_capsule("widget")
        done = studio.generate()
        self.assertEqual(done.returncode, 0, done.stderr)
        registry = studio.registry()
        glob = getattr(template_leg, "CAPSULE_DISCOVERY_GLOB", None)
        self.assertEqual(registry.get("source"), NEW_SOURCE,
                         "the registry's top-level source does not describe the discovery performed")
        self.assertEqual(registry.get("source"), f"vault/capsules/{glob} frontmatter",
                         "the registry's top-level source does not describe the discovery performed "
                         f"(the generator globs {glob!r})")
        self.assertIn("widget", registry_rows(registry),
                      "the Studio-prefixed type widget is not in the registry")

    @as_assertion
    def test_every_shipped_capsule_plus_one_studio_capsule_adds_only_its_row(self):
        baseline = load_baseline(self)
        studio = Studio("shipped", real_capsules=True)
        self.addCleanup(studio.close)
        studio.add_capsule("widget")
        done = studio.generate()
        self.assertEqual(done.returncode, 0, f"the generator refused: {done.stderr}")
        current = studio.registry()
        observed, problems = classify_registry_delta(baseline, current, studio.root)
        self.assertEqual(problems, [], "a shipped row moved when a Studio capsule was added")
        self.assertIn("b", observed, "the Studio-prefixed type widget is not in the registry")
        self.assertEqual(observed - AMENDED_SINCE_BASELINE, set(OBSERVED_AT_THIS_STEP),
                         f"observed {sorted(observed)}, expected exactly {sorted(OBSERVED_AT_THIS_STEP)}")
        row = registry_rows(current)["widget"]
        self.assertEqual(row["mint_mode"], "human")
        self.assertEqual(row["capsule_path"], "vault/capsules/acme-widget.capsule.md")
        self.assertEqual(row["mint_template"], "vault/capsules/templates/acme-widget.template.md")

    @as_assertion
    def test_a_locked_studio_type_is_listed_and_minted_through_the_cli(self):
        studio = Studio("cli", with_tools=True)
        self.addCleanup(studio.close)
        studio.add_capsule("widget")
        done = studio.generate()
        self.assertEqual(done.returncode, 0, done.stderr)
        built = studio.rebuild_index()
        self.assertEqual(built.returncode, 0, built.stdout[-2000:] + built.stderr[-2000:])
        listed = studio.mint("--list-types")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("widget", listed.stdout.split(),
                      "the Studio-prefixed type widget is not listed by --list-types")
        minted = studio.mint("--type", "widget", "--author", "probe-p1")
        self.assertEqual(minted.returncode, 0,
                         f"--type widget did not mint the Studio-prefixed type widget: {minted.stderr}")
        uid = minted.stdout.strip().splitlines()[0].strip()
        record = studio.root / "vault" / "files" / f"{uid}.md"
        self.assertTrue(record.is_file(), f"no record at {record}")
        text = record.read_text(encoding="utf-8")
        self.assertIn("type: widget", text)
        # Verified by the Studio's own template: the unfilled section is reported...
        first = studio.check_one(uid)
        self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
        self.assertIn("INCOMPLETE", first.stdout)
        # ...and once filled, the record passes.
        record.write_text(text.replace("<!-- REQUIRED: the customer this record is about -->",
                                       "Northwind, the pilot customer."), encoding="utf-8")
        second = studio.check_one(uid)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertNotIn("SKIP", second.stdout)

    @as_assertion
    def test_a_capsule_written_after_the_first_resolve_is_found(self):
        """Design point 1: front matter is read once per change, not once per process
        forever. A scratch Studio that adds or edits a capsule after a resolve is seen."""
        studio = Studio("cache")
        self.addCleanup(studio.close)
        self.assertIsNone(template_leg.effective_capsule(studio.root, "widget"))
        capsule = studio.add_capsule("widget", status="draft")
        found = template_leg.effective_capsule(studio.root, "widget")
        self.assertIsNotNone(found, "the Studio-prefixed type widget is not found after it was written")
        self.assertEqual(found.status, "draft")
        studio.set_status(capsule, "locked")
        self.assertEqual(template_leg.effective_capsule(studio.root, "widget").status, "locked",
                         "an edited capsule was read from a stale cache")
        self.assertEqual(template_leg.capsule_path_for_type(studio.root, "widget"), capsule)
        capsule.unlink()
        self.assertIsNone(template_leg.effective_capsule(studio.root, "widget"),
                          "a removed capsule still resolves")

    @as_assertion
    def test_the_draft_gate_moves_a_measured_registry_only_by_c(self):
        """Builder B, AC1 (c) and AC3. The gate's delta, measured: the same frozen
        capsules regenerated after the gate differ from the pre-gate registry ONLY by
        (c), on exactly the rows whose capsule declares a mode and is not locked or
        active, and every other row (the locked, the active, and the draft and retired
        capsules that declare no mode) is byte-identical."""
        baseline = load_gate_baseline(self)
        studio = gate_studio(self)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "the generator refused the gate fixture:" + quoted(done.stderr))
        current = studio.registry()
        observed, problems = classify_registry_delta(baseline, current, studio.root)
        self.assertEqual(problems, [], "the draft gate moved a row AC1 (c) does not allow")
        self.assertEqual(observed, {"c"},
                         f"the draft gate's delta over its measured registry is {sorted(observed)}, not "
                         "exactly (c): the gate does not read the capsule's status")
        blocked = {row["type"]: row.get("mint_blocked") for row in current["types"] if "mint_blocked" in row}
        self.assertEqual(blocked, {"gizmo": "capsule status draft", "relic": "capsule status retired",
                                   "engine": "capsule status draft", "bare": "capsule status none"},
                         "mint_blocked is not on exactly the rows whose capsule declares a mode and is not "
                         "locked or active")
        before, after = registry_rows(baseline), registry_rows(current)
        for name in ("sound", "compat", "plain", "gone"):
            self.assertEqual(row_bytes(after.get(name)), row_bytes(before.get(name)),
                             f"the {name} row moved: only a row the gate blocks may change")


# ===================================================== AC6 (generic leg) ========

class GenericVerificationResolvesStudioTypes(unittest.TestCase):
    """AC6, first half: check-one and the validator verify a Studio type's instances
    through the same resolver the mint uses, with the existing generic leg."""

    def studio(self, label: str) -> Studio:
        studio = Studio(label)
        self.addCleanup(studio.close)
        return studio

    @as_assertion
    def test_a_planted_malformed_instance_is_reported_by_check_one_and_validate(self):
        studio = self.studio("planted")
        studio.add_capsule("widget")
        self.assertEqual(studio.generate().returncode, 0)
        studio.add_record("a1a1a1a1", "widget", sections=(), placeholder_in="Notes")
        done = studio.check_one("a1a1a1a1")
        self.assertEqual(done.returncode, 1,
                         "check-one reported the planted malformed widget instance clean: "
                         + done.stdout + done.stderr)
        self.assertIn("MISSING-SECTION", done.stdout)
        self.assertIn("'Customer'", done.stdout)
        self.assertIn("INCOMPLETE", done.stdout)
        report = section_lines(studio.validate(), "Live Template + Body Shape")
        mine = [line for line in report if "a1a1a1a1" in line]
        self.assertTrue(any("MISSING-SECTION" in line and "'Customer'" in line for line in mine),
                        "tropo-validate reported the planted malformed widget instance clean: "
                        + "\n".join(report))
        self.assertTrue(any("INCOMPLETE" in line for line in mine),
                        "tropo-validate reported the planted malformed widget instance clean "
                        "(the surviving placeholder): " + "\n".join(report))

    @as_assertion
    def test_a_well_formed_instance_passes_and_was_actually_verified(self):
        studio = self.studio("wellformed")
        studio.add_capsule("widget")
        self.assertEqual(studio.generate().returncode, 0)
        studio.add_record("b2b2b2b2", "widget")
        done = studio.check_one("b2b2b2b2")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("SKIP", done.stdout,
                         "check-one reported the planted malformed widget instance clean: it "
                         "skipped the type instead of verifying it")
        report = section_lines(studio.validate(), "Live Template + Body Shape")
        self.assertFalse([line for line in report if "b2b2b2b2" in line], report)
        self.assertTrue(any(line.startswith("[PASS] 1 current template-governed") for line in report),
                        "tropo-validate reported the planted malformed widget instance clean: it "
                        "never checked the type: " + "\n".join(report))

    @as_assertion
    def test_an_instance_of_a_type_that_stopped_minting_still_validates(self):
        studio = self.studio("stopped")
        # Retired, though it once minted (its capsule still declares the human binding).
        studio.add_capsule("relic", status="retired")
        # Locked, never mintable: the leg is embedded in the capsule.
        studio.add_capsule("gadget", mode="disabled", embedded=True)
        self.assertEqual(studio.generate().returncode, 0)
        for type_name, good, bad in (("relic", "c3c3c3c3", "c4c4c4c4"),
                                     ("gadget", "d5d5d5d5", "d6d6d6d6")):
            studio.add_record(good, type_name)
            studio.add_record(bad, type_name, sections=())
            done = studio.check_one(good)
            self.assertEqual(done.returncode, 0, f"{type_name}: " + done.stdout + done.stderr)
            self.assertNotIn("SKIP", done.stdout, f"{type_name} was skipped, not verified")
            done = studio.check_one(bad)
            self.assertEqual(done.returncode, 1,
                             f"check-one reported the planted malformed widget instance clean "
                             f"({type_name}, a type that stopped minting): " + done.stdout)
            self.assertIn("MISSING-SECTION", done.stdout)
        report = section_lines(studio.validate(), "Live Template + Body Shape")
        for bad in ("c4c4c4c4", "d6d6d6d6"):
            self.assertTrue(any(bad in line and "MISSING-SECTION" in line for line in report),
                            f"tropo-validate reported the planted malformed widget instance clean "
                            f"({bad}): " + "\n".join(report))

    @as_assertion
    def test_the_validator_shape_checks_a_studio_capsules_lock(self):
        """The generic capsule section: a Studio capsule's lock is locked_by and
        locked_at (ERROR on shape); whether locked_by is the principal is WARN."""
        studio = self.studio("lockshape")
        studio.add_principal()
        studio.add_capsule("sound")                                    # mike, a date: clean
        studio.add_capsule("bare", locked_by=None, locked_at=None)     # locked, no lock fields
        studio.add_capsule("vague", locked_at="last tuesday")          # not a date
        studio.add_capsule("agentlock", locked_by="zed-z1")            # not a human principal
        studio.add_capsule("sketch", status="draft", locked_by=None, locked_at=None)
        report = section_lines(studio.validate(), STUDIO_SECTION)
        self.assertTrue(report, f"no {STUDIO_SECTION} section in the validator's output")

        def about(name):
            return [line for line in report if f"acme-{name}.capsule.md" in line]

        self.assertFalse(about("sound"), report)
        self.assertFalse(about("sketch"), report)
        bare = about("bare")
        self.assertTrue(any(line.startswith("[ERROR]") and "locked_by" in line for line in bare), report)
        self.assertTrue(any(line.startswith("[ERROR]") and "locked_at" in line for line in bare), report)
        self.assertTrue(any(line.startswith("[ERROR]") and "locked_at" in line for line in about("vague")),
                        report)
        agent = about("agentlock")
        self.assertTrue(any(line.startswith("[WARN]") and "principal" in line for line in agent), report)
        self.assertFalse([line for line in agent if line.startswith("[ERROR]")], report)


# ===================================================== AC2 ======================

class NamesDoNotCollide(unittest.TestCase):
    """AC2: two capsules of one origin declaring one name are refused with both
    files named; a Studio and a Tropo capsule sharing a name never are; the
    generator never reads the image manifest."""

    def studio(self, label: str, **kwargs) -> Studio:
        studio = Studio(label, **kwargs)
        self.addCleanup(studio.close)
        return studio

    @as_assertion
    def test_the_generator_succeeds_in_all_three_contexts(self):
        refused = []
        # 1. The Argo source tree: no Studio capsule, no image manifest.
        out = Path(tempfile.mkdtemp(prefix="studio-types-argo-")) / "mint-registry.json"
        self.addCleanup(shutil.rmtree, out.parent, True)
        argo = run_tool(TOOLS, "tropo-generate-mint-registry.py", "--vault-path", str(ROOT),
                        "--output", str(out))
        if argo.returncode != 0:
            refused.append(f"the Argo source-tree context refused: {argo.stderr.strip()}")
        # 2. A customer Studio holding one Studio capsule and an image manifest.
        customer = self.studio("customer", real_capsules=True)
        customer.add_capsule("widget")
        manifest = customer.root / "tropo-image-manifest.json"
        manifest.write_text(json.dumps({"files": {
            p.relative_to(customer.root).as_posix(): "0" * 64
            for p in sorted(customer.capsules.glob("tropo-*.capsule.md"))}}), encoding="utf-8")
        registries = []
        for state in ("present", "unreadable", "absent"):
            if state == "unreadable":
                manifest.write_text("{ not json", encoding="utf-8")
            elif state == "absent":
                manifest.unlink()
            done = customer.generate()
            if done.returncode != 0:
                refused.append(f"the customer-Studio context (manifest {state}) refused: "
                               f"{done.stderr.strip()}")
                continue
            registries.append((customer.capsules / "mint-registry.json").read_bytes())
        # 3. A build-staging tree: the shipped capsules, and no manifest yet.
        staging = self.studio("staging", real_capsules=True)
        done = staging.generate()
        if done.returncode != 0:
            refused.append(f"the build-staging context (no manifest yet) refused: {done.stderr.strip()}")
        self.assertFalse(refused, "registry generation refused a legitimate context:\n"
                         + "\n".join(refused))
        self.assertEqual(len(set(registries)), 1,
                         "the registry changed with the image manifest: the generator read it")
        self.assertIn("widget", registry_rows(customer.registry()))
        self.assertEqual(registry_rows(staging.registry()),
                         registry_rows(json.loads(out.read_text(encoding="utf-8"))))

    @as_assertion
    def test_two_studio_capsules_declaring_one_name_are_refused_naming_both(self):
        studio = self.studio("studiodup")
        studio.add_capsule("widget")
        studio.add_capsule("case")
        self.assertEqual(studio.generate().returncode, 0)
        before = (studio.capsules / "mint-registry.json").read_bytes()
        studio.add_capsule("case", prefix="beta")
        done = studio.generate()
        self.assertNotEqual(done.returncode, 0,
                            "two Studio capsules declaring case were silently accepted: " + done.stderr)
        self.assertIn("acme-case.capsule.md", done.stderr)
        self.assertIn("beta-case.capsule.md", done.stderr)
        self.assertEqual((studio.capsules / "mint-registry.json").read_bytes(), before,
                         "a refused run rewrote the committed registry")
        self.assertRaises(template_leg.TemplateLegError, template_leg.effective_capsule,
                          studio.root, "case")
        checked = studio.check_one(studio.add_record("f1f1f1f1", "case").stem)
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("TEMPLATE-BINDING", checked.stdout)

    @as_assertion
    def test_two_studio_capsules_are_refused_when_a_tropo_twin_sorts_before_them(self):
        """T110, from my own mutant of the collision check: it looks at every capsule of
        a name and not only at the first one discovery meets. tropo-case sorts before
        yankee-case and zeta-case, so a check that compared each capsule with the first
        alone would see one Tropo capsule and accept two Studio capsules declaring one
        name (a Studio and a Tropo twin sharing a name is no refusal)."""
        studio = self.studio("studiodup-tropofirst")
        studio.add_capsule("widget")
        studio.add_capsule("case", prefix="tropo", locked_by=None, locked_at=None)
        studio.add_capsule("case", prefix="yankee")
        self.assertEqual(studio.generate().returncode, 0, "a Studio and a Tropo twin sharing a name was refused")
        before = (studio.capsules / "mint-registry.json").read_bytes()
        studio.add_capsule("case", prefix="zeta")
        done = studio.generate()
        self.assertNotEqual(done.returncode, 0, "two Studio capsules declaring case were silently accepted "
                            "beside a Tropo twin that sorts first: " + done.stderr)
        self.assertIn("yankee-case.capsule.md", done.stderr)
        self.assertIn("zeta-case.capsule.md", done.stderr)
        self.assertEqual((studio.capsules / "mint-registry.json").read_bytes(), before,
                         "a refused run rewrote the committed registry")

    @as_assertion
    def test_two_tropo_capsules_declaring_one_name_are_refused_naming_both(self):
        studio = self.studio("tropodup")
        studio.add_capsule("case", prefix="tropo", declare_name=False, locked_by=None, locked_at=None)
        studio.add_capsule("case", prefix="tropo", filename="tropo-case-legacy.capsule.md",
                           locked_by=None, locked_at=None)
        done = studio.generate()
        self.assertNotEqual(done.returncode, 0, "two Tropo capsules declaring case were accepted")
        self.assertIn("tropo-case.capsule.md", done.stderr)
        self.assertIn("tropo-case-legacy.capsule.md", done.stderr)

    @as_assertion
    def test_a_studio_and_a_tropo_capsule_sharing_a_name_is_not_a_refusal(self):
        studio = self.studio("crossorigin")
        plant_local_case(studio)
        arrive_tropo_case(studio)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "a Studio/Tropo collision stopped the generator: " + done.stderr)
        warned = [line for line in done.stderr.splitlines() if "case" in line]
        self.assertTrue(any("acme-case.capsule.md" in line and "tropo-case.capsule.md" in line
                            and "governs" in line and "inactive" in line for line in warned),
                        "the collision was not reported with both files, the effective one and "
                        "the inactive one: " + done.stderr)
        self.assertEqual(registry_rows(studio.registry())["case"]["capsule_path"],
                         "vault/capsules/acme-case.capsule.md")

    @as_assertion
    def test_discovery_reports_a_malformed_capsule_and_every_other_type_still_mints(self):
        """Design point 4. tropo-<x> with no name declares x; a Studio file must
        declare name and end -<name>.capsule.md; Tropo-x is Tropo's spelling of a
        reserved prefix, so it is never a Studio's and governs nothing."""
        studio = self.studio("discovery")
        studio.add_capsule("widget")
        studio.add_capsule("gizmo", prefix="tropo", declare_name=False, locked_by=None, locked_at=None)
        studio.add_capsule("nameless", declare_name=False)
        studio.add_capsule("thing", filename="acme-wrong.capsule.md")
        studio.add_capsule("shout", filename="Tropo-shout.capsule.md")
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "a malformed Studio capsule stopped every type: " + done.stderr)
        rows = registry_rows(studio.registry())
        self.assertIn("widget", rows)
        self.assertIn("gizmo", rows, "a tropo- capsule with no name did not declare its filename type")
        for absent in ("nameless", "thing", "shout"):
            self.assertNotIn(absent, rows)
        for fname, reason in (("acme-nameless.capsule.md", "must declare name"),
                              ("acme-wrong.capsule.md", "-thing.capsule.md"),
                              ("Tropo-shout.capsule.md", "never a Studio's")):
            self.assertTrue(any(fname in line and reason in line for line in done.stderr.splitlines()),
                            f"{fname} was not reported by file and reason: {done.stderr}")
        report = section_lines(studio.validate(), STUDIO_SECTION)
        for fname in ("acme-nameless.capsule.md", "acme-wrong.capsule.md", "Tropo-shout.capsule.md"):
            self.assertTrue(any(fname in line for line in report),
                            f"tropo-validate did not name {fname}: {report}")

    @as_assertion
    def test_the_validator_warns_on_a_tropo_capsule_outside_the_image_manifest(self):
        studio = self.studio("manifest")
        studio.add_capsule("gizmo", prefix="tropo", locked_by=None, locked_at=None)
        report = section_lines(studio.validate(), STUDIO_SECTION)
        self.assertFalse([line for line in report if "image manifest" in line],
                         "warned about an image manifest this Studio does not have: " + "\n".join(report))
        (studio.root / "tropo-image-manifest.json").write_text(json.dumps({"files": {
            f"vault/capsules/{template_leg.CAPSULE_DEFINITION_CAPSULE}": "0" * 64}}), encoding="utf-8")
        report = section_lines(studio.validate(), STUDIO_SECTION)
        hits = [line for line in report if "tropo-gizmo.capsule.md" in line and "image manifest" in line]
        self.assertTrue(hits and all(line.startswith("[WARN]") for line in hits),
                        "no WARN for a tropo- capsule outside the image manifest: " + "\n".join(report))
        self.assertFalse([line for line in report if template_leg.CAPSULE_DEFINITION_CAPSULE in line
                          and "image manifest" in line], report)
        self.assertEqual(studio.generate().returncode, 0, "the reservation WARN became a refusal")


# ===================================================== AC6 (readers) ============

class UnsupportedLifecycleIsNotRegistered(unittest.TestCase):
    """AC6: a Studio-prefixed capsule's lifecycle declaration is skipped by both
    loaders (never registered under its prefixed filename) and the validator WARNs;
    an effective tropo- capsule still registers."""

    def studio(self, label: str) -> Studio:
        studio = Studio(label)
        self.addCleanup(studio.close)
        return studio

    @as_assertion
    def test_a_studio_lifecycle_declaration_is_registered_by_neither_loader(self):
        studio = self.studio("studiolifecycle")
        plant_local_case(studio, lifecycle=True)
        self.assertEqual(studio.generate().returncode, 0)
        pairings, machines = lifecycle_view(studio.root)
        for loader, view in (("lifecycle_pairing", pairings), ("lifecycle_machine", machines)):
            prefixed = sorted(name for name, fname in view.items() if fname == "acme-case.capsule.md")
            self.assertFalse(prefixed, f"{loader}: the Studio lifecycle declaration was registered "
                                       f"under its prefixed filename: {prefixed}")
            self.assertNotIn("acme-case", view, f"{loader} registered under its prefixed filename")
            self.assertNotIn("case", view, f"{loader} applied a Studio lifecycle declaration")
        checked = studio.check_one(LOCAL_FAILS_TROPO[0])
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        report = section_lines(studio.validate(), STUDIO_SECTION)
        self.assertTrue(any(line.startswith("[WARN]") and "acme-case.capsule.md" in line
                            and "lifecycle" in line for line in report),
                        "tropo-validate did not WARN naming the skipped Studio lifecycle declaration: "
                        + "\n".join(report))

    @as_assertion
    def test_an_effective_tropo_capsule_still_registers(self):
        studio = self.studio("tropolifecycle")
        arrive_tropo_case(studio)
        pairings, machines = lifecycle_view(studio.root)
        self.assertEqual(pairings.get("case"), "tropo-case.capsule.md")
        self.assertEqual(machines.get("case"), "tropo-case.capsule.md")
        # And when it governs because the Studio twin is only a draft.
        drafted = self.studio("drafttwin")
        plant_local_case(drafted, status="draft")
        arrive_tropo_case(drafted)
        pairings, machines = lifecycle_view(drafted.root)
        self.assertEqual(pairings.get("case"), "tropo-case.capsule.md",
                         "the effective tropo- capsule did not register (the Studio twin is a draft)")
        self.assertEqual(machines.get("case"), "tropo-case.capsule.md")


class InactiveTropoTwinDoesNotGovern(unittest.TestCase):
    """AC6: the arrival-before-adoption fixture. A locked local `case` type with
    active records; an incompatible Tropo `case` (lifecycle and enum) arrives; the
    local records validate exactly as before, through every reader."""

    def observe(self, studio: Studio) -> dict:
        allowed, warnings = enum_reader(studio.root, "case")
        pairings, machines = lifecycle_view(studio.root)
        checks = {uid: studio.check_one(uid) for uid in (*LOCAL_FAILS_TROPO, LOCAL_PASSES_BOTH)}
        return {
            "pairings": pairings, "machines": machines,
            "enum": allowed, "enum_warnings": warnings,
            "check_one": {uid: (done.returncode, done.stdout) for uid, done in checks.items()},
            "validate": record_lines(studio.validate(), (*LOCAL_FAILS_TROPO, LOCAL_PASSES_BOTH)),
        }

    @as_assertion
    def test_the_local_records_validate_exactly_as_before_the_twin_arrived(self):
        studio = Studio("arrival")
        self.addCleanup(studio.close)
        plant_local_case(studio)
        self.assertEqual(studio.generate().returncode, 0)
        before = self.observe(studio)
        self.assertEqual({uid: rc for uid, (rc, _out) in before["check_one"].items()},
                         {uid: 0 for uid in (*LOCAL_FAILS_TROPO, LOCAL_PASSES_BOTH)}, before["check_one"])
        arrive_tropo_case(studio)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, done.stderr)
        after = self.observe(studio)
        self.assertNotIn("case", after["pairings"],
                         "the lifecycle loaders registered the inactive Tropo twin: an unknown-status "
                         "finding on the local case records follows")
        self.assertNotIn("case", after["machines"],
                         "the lifecycle machine loader registered the inactive Tropo twin: an "
                         "unknown-status finding on the local case records follows")
        self.assertEqual(after["enum"], set(),
                         "the enum reader enforced the inactive Tropo twin's status enum on the local "
                         f"case records: {sorted(after['enum'])}")
        self.assertEqual(after["enum_warnings"], [],
                         "the enum reader enforced the inactive Tropo twin's status enum on the local "
                         f"case records: {after['enum_warnings']}")
        for uid, (rc, out) in after["check_one"].items():
            self.assertNotIn("unknown-source-status", out,
                             f"check-one gave the local case record {uid} an unknown-status finding "
                             "from the inactive Tropo twin")
            self.assertEqual(rc, 0, f"the local record {uid} that passes the Studio capsule is reported "
                                    f"invalid after the Tropo twin arrived: {out}")
        self.assertEqual(after["check_one"], before["check_one"],
                         "check-one reads the local case records differently after the arrival")
        self.assertEqual(after["validate"], before["validate"],
                         "tropo-validate reads the local case records differently after the arrival "
                         "(an unknown-status or enum finding from the inactive twin)")


# ===================================================== AC10 =====================

class AdoptionAndRollbackKeepRecords(unittest.TestCase):
    """AC10: one deterministic rule resolves a name two capsules declare; nothing
    flips automatically; adoption is the principal's previewed choice (retire the
    Studio twin) and keeps both definitions and every record."""

    def studio(self, label: str, **kwargs) -> Studio:
        studio = Studio(label, **kwargs)
        self.addCleanup(studio.close)
        return studio

    @as_assertion
    def test_the_state_order_decides_never_the_file_order(self):
        expected = {
            ("locked", "locked"): "studio", ("locked", "active"): "studio",
            ("locked", "draft"): "studio", ("locked", "retired"): "studio",
            ("draft", "locked"): "tropo", ("draft", "active"): "tropo",
            ("retired", "locked"): "tropo", ("retired", "active"): "tropo",
            ("draft", "draft"): "studio", ("draft", "retired"): "studio",
            ("retired", "draft"): "tropo", ("retired", "retired"): "studio",
        }
        for prefix in ("aaa", "zzz"):   # sorts before tropo-, and after it
            for (studio_status, tropo_status), origin in expected.items():
                studio = Studio(f"order-{prefix}")
                try:
                    studio.add_capsule("case", prefix=prefix, status=studio_status)
                    studio.add_capsule("case", prefix="tropo", status=tropo_status,
                                       locked_by=None, locked_at=None)
                    chosen = template_leg.effective_capsule(studio.root, "case")
                    self.assertEqual(
                        chosen.origin if chosen else None, origin,
                        f"Studio {studio_status} ({prefix}-case) vs Tropo {tropo_status}: the "
                        f"{origin} capsule must govern")
                finally:
                    studio.close()

    def callers(self, studio: Studio) -> dict:
        """Which capsule each caller treats as governing `case`: 'studio' or 'tropo'."""
        def origin_of(name):
            return "tropo" if str(name).startswith("tropo-") else "studio"

        seen = {}
        row = registry_rows(studio.registry()).get("case") or {}
        seen["generator"] = origin_of(Path(row.get("capsule_path", "")).name)
        seen["resolver"] = origin_of(template_leg.capsule_path_for_type(studio.root, "case").name)
        seen["mint"] = origin_of(template_leg.load_mint_template(studio.root, "case").capsule_path.name)
        seen["verifier"] = origin_of(template_leg.load_verifier_template(studio.root, "case").capsule_path.name)
        uid = LOCAL_FAILS_TROPO[0]
        checked = studio.check_one(uid)
        seen["check-one"] = ("tropo" if "'Incident'" in checked.stdout
                             else "studio" if checked.returncode == 0 else f"? {checked.stdout}")
        lines = record_lines(studio.validate(), (uid,))
        seen["validate"] = ("tropo" if any("Incident" in l or "enforced set" in l for l in lines)
                            else "studio" if not lines else f"? {lines}")
        pairings, machines = lifecycle_view(studio.root)
        seen["lifecycle_pairing"] = origin_of(pairings["case"]) if "case" in pairings else "studio"
        seen["lifecycle_machine"] = origin_of(machines["case"]) if "case" in machines else "studio"
        allowed, _warnings = enum_reader(studio.root, "case")
        seen["enum reader"] = "tropo" if allowed == TROPO_CASE_STATUSES else "studio" if not allowed else f"? {allowed}"
        return seen

    @as_assertion
    def test_every_caller_agrees_on_the_effective_capsule(self):
        for studio_status, governs in (("locked", "studio"), ("draft", "tropo")):
            studio = self.studio(f"agree-{studio_status}")
            plant_local_case(studio, status=studio_status)
            arrive_tropo_case(studio)
            self.assertEqual(studio.generate().returncode, 0)
            seen = self.callers(studio)
            self.assertEqual(seen, {caller: governs for caller in seen},
                             f"callers disagree on the capsule that governs case (Studio twin "
                             f"{studio_status}; the {governs} capsule governs): {seen}")

    @as_assertion
    def test_a_collision_never_stops_the_other_types(self):
        studio = self.studio("nostop")
        studio.add_capsule("widget")
        plant_local_case(studio)
        arrive_tropo_case(studio)
        done = studio.generate()
        self.assertEqual(done.returncode, 0,
                         "the generator stopped on a Studio/Tropo collision and the fixture's other "
                         "types stopped minting: " + done.stderr)
        self.assertIn("widget", registry_rows(studio.registry()))
        leg = template_leg.load_mint_template(studio.root, "widget")
        self.assertEqual(leg.capsule_path.name, "acme-widget.capsule.md")

    @as_assertion
    def test_the_twin_arriving_changes_nothing_for_the_local_records(self):
        studio = self.studio("noflip")
        plant_local_case(studio)
        arrive_tropo_case(studio)
        self.assertEqual(studio.generate().returncode, 0)
        for uid in (*LOCAL_FAILS_TROPO, LOCAL_PASSES_BOTH):
            done = studio.check_one(uid)
            self.assertEqual(done.returncode, 0,
                             f"the local record {uid} that passes the Studio capsule is reported invalid "
                             f"once the Tropo twin arrived: {done.stdout}")

    @as_assertion
    def test_the_adoption_preflight_previews_without_writing(self):
        studio = self.studio("preflight")
        plant_local_case(studio)
        arrive_tropo_case(studio)
        self.assertEqual(studio.generate().returncode, 0)
        before = tree_bytes(studio.root)
        done = studio.generate("--adoption-preflight")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(tree_bytes(studio.root), before, "the adoption preflight wrote to the Studio")
        out = done.stdout
        self.assertIn("vault/capsules/acme-case.capsule.md", out)
        self.assertIn("vault/capsules/tropo-case.capsule.md", out)
        self.assertRegex(out, r"governs:\s+vault/capsules/acme-case\.capsule\.md")
        self.assertRegex(out, r"inactive:\s+vault/capsules/tropo-case\.capsule\.md")
        failing = [line for line in out.splitlines() if "WOULD FAIL" in line]
        for uid in LOCAL_FAILS_TROPO:
            mine = [line for line in failing if uid in line]
            self.assertTrue(mine, f"the preflight did not list {uid} as failing under Tropo's capsule: {out}")
            self.assertIn("'Incident'", mine[0])
            self.assertIn("status", mine[0])
        self.assertFalse([line for line in failing if LOCAL_PASSES_BOTH in line],
                         f"the preflight listed a record that passes Tropo's capsule: {out}")

    @as_assertion
    def test_retiring_the_studio_twin_keeps_its_file_and_every_record(self):
        """Adoption is the principal's act: retire the Studio twin. Both definitions
        and every record stay; what fails Tropo's capsule is then reported by name."""
        studio = self.studio("retire")
        local = plant_local_case(studio)
        arrive_tropo_case(studio)
        self.assertEqual(studio.generate().returncode, 0)
        records = {uid: (studio.root / "vault" / "files" / f"{uid}.md").read_bytes()
                   for uid in (*LOCAL_FAILS_TROPO, LOCAL_PASSES_BOTH)}
        studio.set_status(local, "retired")
        local.write_text(local.read_text(encoding="utf-8").replace(
            "---\n\n# case", "retired_by: mike\nretired_at: '2026-10-06'\n---\n\n# case", 1),
            encoding="utf-8")
        self.assertEqual(studio.generate().returncode, 0)
        self.assertTrue(local.is_file(), "retiring the Studio twin removed its capsule file")
        for uid, raw in records.items():
            self.assertEqual((studio.root / "vault" / "files" / f"{uid}.md").read_bytes(), raw,
                             f"retiring the Studio twin changed the record {uid}")
        self.assertEqual(template_leg.effective_capsule(studio.root, "case").origin, "tropo")
        for uid in LOCAL_FAILS_TROPO:
            done = studio.check_one(uid)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn(f"{uid} (case): MISSING-SECTION", done.stdout)
            self.assertIn("'Incident'", done.stdout)
            self.assertIn("unknown-source-status", done.stdout)
        self.assertEqual(studio.check_one(LOCAL_PASSES_BOTH).returncode, 0)
        lines = record_lines(studio.validate(), LOCAL_FAILS_TROPO)
        for uid in LOCAL_FAILS_TROPO:
            self.assertTrue(any(uid in line and "Incident" in line for line in lines), lines)
            self.assertTrue(any(uid in line and "enforced set" in line for line in lines), lines)
        allowed, warnings = enum_reader(studio.root, "case")
        self.assertEqual(allowed, TROPO_CASE_STATUSES)
        self.assertTrue(warnings)

    def test_the_state_order_is_one_strict_ranking_and_active_is_not_a_studios_lock(self):
        """AC10's state order, pinned as ONE table over (origin, status) so a status that moves rank turns it red.

        Added by Talos T109 after a mutant of his own survived builder A's tests: an `active` STUDIO capsule ranked as
        a locked one, so a hand-written `status: active` Studio capsule outranked a locked Tropo twin. AC3: `active` is
        accepted only for a `tropo-` capsule (explicit compatibility for the existing active ones); it is not the
        principal's lock, and AC10 puts only a LOCKED Studio capsule first."""
        def rank(origin, status):
            return template_leg.resolution_rank(template_leg.CapsuleDeclaration(
                path=Path("x.capsule.md"), rel="vault/capsules/x.capsule.md", name="x",
                origin=origin, status=status, frontmatter={}, sha256=""))

        studio, tropo = template_leg.ORIGIN_STUDIO, template_leg.ORIGIN_TROPO
        order = [
            (studio, "locked"),                                   # (1)
            (tropo, "locked"), (tropo, "active"),                 # (2), one rank
            (studio, "draft"), (tropo, "draft"),                  # (3), Studio then Tropo
            (studio, "retired"), (tropo, "retired"),              # (4), Studio then Tropo
            (studio, "active"), (studio, "anything-else"),        # named by no rule: after retired
            (tropo, "anything-else"),
        ]
        ranks = [rank(origin, status) for origin, status in order]
        self.assertEqual(rank(tropo, "locked"), rank(tropo, "active"), "a locked and an active Tropo capsule rank alike")
        self.assertEqual(rank(studio, "active"), rank(studio, "anything-else"),
                         "an active Studio capsule is a status the order does not name")
        # non-decreasing along the order above, and a Studio/Tropo pair of one status never ties
        self.assertEqual(ranks, sorted(ranks), f"the state order is not respected: {list(zip(order, ranks))}")
        for status in ("draft", "retired"):
            self.assertLess(rank(studio, status), rank(tropo, status), f"a Studio {status} must outrank a Tropo one")
        self.assertGreater(rank(studio, "active"), rank(studio, "retired"),
                           "an active STUDIO capsule must rank after a retired one: it is not the principal's lock")
        self.assertGreater(rank(studio, "active"), rank(tropo, "locked"),
                           "a hand-written active Studio capsule must not outrank a locked Tropo twin")


# ============================ AC7 (the capsule's text) and AC5 (the draft scaffold) =====
# Builder D. The capsule-definition capsule is amended in EXACTLY eight places and
# declares its mint binding; its draft scaffold lives beside the other companion
# templates. The tests below read the capsule and the template as files and, where
# the claim is behavioural (the template loads, stamps, verifies), run the real
# template leg on a scratch Studio.

FM_AMENDMENT_KEYS = frozenset({
    # edit 8: the version bump with the amendment note, and who/when; and the compatible
    # stamps list, which gains 1.2 (the version this amendment lands on)
    "version", "modified", "modified_by", "v1_3_amendment_note", "compatible_capsule_versions",
    # edit 4 and the binding the registry reads (AC1 (a))
    "name", "mint_basename", "mint_mode", "mint_template", "mint_template_version",
    "mint_template_sha256", "mint_output_home",
})

#: The body sections that carry one of the eight edits. Every other region of the
#: capsule must be byte-identical to the version 1.2 snapshot.
EDITED_SECTIONS = ("Capsule Kinds", "Changelog", "Governance Rules", "Intent",
                   "Required Frontmatter", "The Three Legs", "Validation Checks", "§Template")

PLANT_TEST = ("tropo-mint-id.py --type <type> --author <slug> "
              "--output-dir agents/<slug>/.tropo-capsule/workspace/<dir>")

LEG_PLACEHOLDER_RE = re.compile(
    r"<!--\s*REQUIRED(?: for [a-z-]+)?:\s*LEG (schema|template|verifier) \((\d) of 3\)[^\n]*?-->")


def capsule_text() -> str:
    return (ROOT / CAPSULE_REL).read_text(encoding="utf-8")


def split_frontmatter(text: str) -> tuple[str, str]:
    assert text.startswith("---\n"), "the capsule does not open with front matter"
    end = text.find("\n---\n", 4)
    assert end != -1, "the capsule's front matter is unterminated"
    return text[4:end], text[end + 5:]


def capsule_sections(body: str) -> list:
    """[(heading, lines)] for the preamble ('') and every `## ` heading that is not
    inside a fence: the scaffold's own `## Intent` lines are content, not sections."""
    sections: list = [["", []]]
    fence = None
    for line in body.split("\n"):
        marker = re.match(r"^(```|~~~)", line)
        if marker:
            if fence is None:
                fence = marker.group(1)
            elif marker.group(1) == fence:
                fence = None
        elif fence is None and line.startswith("## "):
            sections.append([line[3:].strip(), [line]])
            continue
        sections[-1][1].append(line)
    return [(heading, lines) for heading, lines in sections]


def section_key(heading: str) -> str:
    return heading.split(" (")[0].strip()


def section_lines_of(text: str, name: str) -> list:
    body = split_frontmatter(text)[1]
    for heading, lines in capsule_sections(body):
        if section_key(heading) == name:
            return lines
    raise AssertionError(f"the capsule has no section {name!r}")


def hunks(old: list, new: list) -> list:
    """The non-equal opcodes of a line diff as (tag, old lines, new lines, old index)."""
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    return [(tag, old[i1:i2], new[j1:j2], i1)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def load_capsule_base(case: unittest.TestCase) -> str:
    """The capsule at version 1.2 (the base this amendment lands on), or a FAILURE naming
    what is missing. Never a skip."""
    if not CAPSULE_BASE.is_file() or not CAPSULE_BASE_PROVENANCE.is_file():
        case.fail(f"the 1.2 snapshot is missing: {CAPSULE_BASE.relative_to(ROOT)} and its "
                  f"provenance {CAPSULE_BASE_PROVENANCE.relative_to(ROOT)} must both be committed")
    raw = CAPSULE_BASE.read_bytes()
    provenance = json.loads(CAPSULE_BASE_PROVENANCE.read_text(encoding="utf-8"))
    case.assertEqual(hashlib.sha256(raw).hexdigest(), provenance.get("sha256"),
                     "the 1.2 snapshot's bytes do not match the sha256 its provenance recorded")
    return raw.decode("utf-8")


def template_file_text(case: unittest.TestCase) -> str:
    path = ROOT / TEMPLATE_REL
    if not path.is_file():
        case.fail(f"the draft scaffold template is missing at {TEMPLATE_REL}")
    return path.read_text(encoding="utf-8")


def in_capsule_scaffold(text: str) -> str:
    heading = template_leg.TEMPLATE_HEADING_RE.search(text)
    assert heading is not None, "the capsule has no §Template heading"
    fence = template_leg.FENCE_RE.search(text, heading.end())
    assert fence is not None, "the capsule's §Template has no ~~~markdown fenced scaffold"
    return fence.group(1)


class SayItAndSayHow(unittest.TestCase):
    """AC7: say it, and say how. The capsule-definition capsule's text: the eight
    amendments, each by what it says, and a guard that no ninth region changed."""

    @as_assertion
    def test_the_meta_row_may_declare_a_template(self):
        """Edit 1."""
        row = next((line for line in section_lines_of(capsule_text(), "Capsule Kinds")
                    if line.startswith("| `meta` |")), None)
        self.assertIsNotNone(row, "the Capsule Kinds table has no meta row")
        self.assertIn("may declare a template", row,
                      "the meta row does not say a meta capsule may declare a template")
        self.assertIn("this capsule does", row)
        self.assertIn("draft scaffold", row,
                      "the meta row does not say capsule-definition declares one because it "
                      "stamps the draft scaffold")
        # The kind and its omissions stay otherwise.
        self.assertIn("OS structure, not instances", row)
        self.assertIn("Schema leg only", row)

    @as_assertion
    def test_rule_1_is_locked_by_the_studios_principal(self):
        """Edit 2."""
        rule = next((line for line in section_lines_of(capsule_text(), "Governance Rules")
                     if line.startswith("1. ")), "")
        self.assertIn("New types enter by proposal", rule)
        self.assertIn("locked by the Studio's principal", rule,
                      "Rule 1 does not say new types are locked by the Studio's principal")
        self.assertIn("Mike in this Studio", rule)
        self.assertNotIn("**locked by Mike**", rule,
                         "Rule 1 still says a new type is locked by Mike, whatever the Studio")

    @as_assertion
    def test_rule_4_and_check_4_name_both_filename_forms(self):
        """Edit 3."""
        text = capsule_text()
        rule = next((line for line in section_lines_of(text, "Governance Rules")
                     if line.startswith("4. ")), "")
        check = next((line for line in section_lines_of(text, "Validation Checks")
                      if line.startswith("4. ")), "")
        self.assertIn("`capsule-filename-type-match`", check)
        for label, line in (("Rule 4", rule), ("check capsule-filename-type-match", check)):
            self.assertIn("tropo-<type>.capsule.md", line,
                          f"{label} does not name a tropo- capsule's filename form")
            self.assertIn("<prefix>-<type>.capsule.md", line,
                          f"{label} does not name a Studio capsule's filename form")
            self.assertIn("name: <type>", line,
                          f"{label} does not say a Studio capsule declares name: <type>")

    @as_assertion
    def test_the_frontmatter_table_gains_name_and_mint_basename(self):
        """Edit 4."""
        lines = section_lines_of(capsule_text(), "Required Frontmatter")
        name = next((line for line in lines if line.startswith("| `name` |")), None)
        basename = next((line for line in lines if line.startswith("| `mint_basename` |")), None)
        self.assertIsNotNone(name, "the frontmatter table has no name row")
        self.assertIn("Studio capsule", name)
        self.assertIn("<prefix>-<type>.capsule.md", name)
        self.assertIsNotNone(basename, "the frontmatter table has no mint_basename row")
        self.assertIn("optional", basename.lower())
        self.assertIn("capsule", basename)
        self.assertIn("<slug>-<uid>.md", basename,
                      "the mint_basename row does not say the default output name is unchanged")
        for field in ("uid", "type", "capsule_kind", "title", "version", "status", "owner"):
            self.assertTrue(any(line.startswith(f"| `{field}` |") for line in lines),
                            f"the amendment dropped the {field} row")

    @as_assertion
    def test_the_mint_refusal_sentence_is_stated_once_with_the_plant_cure_for_a_draft_only(self):
        """Edit 5."""
        text = capsule_text()
        self.assertEqual(text.count("refuses** when the capsule is absent"), 1,
                         "the mint-refusal sentence is not stated exactly once")
        legs = section_lines_of(text, "The Three Legs")
        sentence = next((line for line in legs if "refuses** when the capsule is absent" in line), "")
        self.assertIn("the Studio's principal locks", sentence,
                      "the refusal's cure still names Mike, not the Studio's principal")
        self.assertEqual(sentence.count("--output-dir"), 1,
                         "the refusal sentence does not carry the plant cure exactly once")
        self.assertIn(PLANT_TEST, sentence)
        draft_at, plant_at, retired_at = (sentence.find("**draft**"), sentence.find("--output-dir"),
                                          sentence.find("**retired**"))
        self.assertTrue(0 <= draft_at < plant_at < retired_at,
                        "the plant cure is not offered for a draft, then the retired case")
        self.assertIn("no plant cure", sentence[retired_at:],
                      "the retired case does not say no plant cure is offered")
        self.assertEqual(sum(line.count("--output-dir") for line in legs), 1)

    @as_assertion
    def test_the_template_comments_carry_the_principals_lock_and_the_plant_test(self):
        """Edit 6: in the in-capsule scaffold and in the template file."""
        for label, scaffold in (("the in-capsule scaffold", in_capsule_scaffold(capsule_text())),
                                ("the template file", template_file_text(self))):
            self.assertIn("the principal's lock flips this", scaffold,
                          f"{label} does not say the principal's lock flips the status")
            self.assertNotIn("Mike's lock flips this", scaffold)
            self.assertIn(PLANT_TEST, scaffold,
                          f"{label} does not name the plant test with --output-dir")

    @as_assertion
    def test_the_template_file_and_the_in_capsule_scaffold_agree(self):
        scaffold = in_capsule_scaffold(capsule_text())
        template = template_file_text(self).rstrip("\n")
        if scaffold != template:
            diff = [line for line in difflib.unified_diff(
                template.split("\n"), scaffold.split("\n"), "template file", "in-capsule scaffold",
                lineterm="", n=0)]
            self.fail("the template file and the in-capsule scaffold disagree:\n" + "\n".join(diff[:20]))

    @as_assertion
    def test_the_intent_paragraph_says_the_five_things(self):
        """Edit 7: one Intent paragraph."""
        text = capsule_text()
        now = [p.strip() for p in "\n".join(section_lines_of(text, "Intent")).split("\n\n")
               if p.strip()]
        before = [p.strip() for p in "\n".join(section_lines_of(load_capsule_base(self), "Intent")
                                               ).split("\n\n") if p.strip()]
        self.assertEqual(len(now), len(before) + 1,
                         f"the Intent gained {len(now) - len(before)} paragraph(s), not exactly one")
        self.assertEqual([p for p in now if p in before], before,
                         "the Intent's existing paragraphs were changed or reordered")
        added = [p for p in now if p not in before]
        self.assertEqual(len(added), 1, "the Intent paragraph added is not one paragraph")
        paragraph = added[0]
        said = {
            "Studios are encouraged to author their own types":
                "encouraged to author their own types" in paragraph,
            "what they are named: the Studio prefix, never tropo-":
                "prefix" in paragraph and "never `tropo-`" in paragraph,
            "where they live: vault/capsules":
                "vault/capsules" in paragraph,
            "who locks: the Studio's principal":
                "the Studio's principal" in paragraph,
            "Tropo may adopt one by renaming it to tropo-<type>":
                "adopt" in paragraph and "renaming it to `tropo-<type>`" in paragraph,
        }
        missing = [claim for claim, ok in said.items() if not ok]
        self.assertFalse(missing, "the Intent paragraph does not say: " + "; ".join(missing))

    @as_assertion
    def test_the_version_bump_the_amendment_note_and_the_changelog_row(self):
        """Edit 8."""
        import yaml
        text = capsule_text()
        fm = yaml.safe_load(split_frontmatter(text)[0])
        base = yaml.safe_load(split_frontmatter(load_capsule_base(self))[0])
        self.assertEqual(base.get("version"), "1.2", "the base snapshot is not the 1.2 capsule on main")
        self.assertEqual(fm.get("version"), "1.3", "the capsule is not at the next free minor, 1.3 (ERM B2 took 1.2)")
        note = fm.get("v1_3_amendment_note")
        self.assertIsInstance(note, str, "no v1_3_amendment_note")
        self.assertIn("f015219a69e7", note, "the amendment note does not name the authorizing spec")
        self.assertIn("locked", note, "the amendment note does not name the spec's lock")
        # The shape of an agent-generation id, not one agent's id: this pinned "talos-t109" until
        # T110 amended the capsule's note, and ERM B2's amendment (which landed first) had set
        # another agent's id before this one.
        self.assertRegex(str(fm.get("modified_by")), r"^[a-z][a-z0-9]*-[a-z]\d+$")
        self.assertRegex(str(fm.get("modified")), r"^\d{4}-\d{2}-\d{2}$")
        for key in ("v1_1_amendment_note", "v1_2_amendment_note", "status", "locked_by", "locked_at",
                    "lock_note", "template_enforced_from", "instance_verifier_severity"):
            self.assertEqual(fm.get(key), base.get(key), f"the amendment changed {key}")
        # B2's compatible stamps list is extended by the version this amendment lands on, never narrowed.
        self.assertEqual(fm.get("compatible_capsule_versions"),
                         list(base.get("compatible_capsule_versions") or []) + ["1.2"],
                         "compatible_capsule_versions is not the base's list plus 1.2")
        rows = [line for line in section_lines_of(text, "Changelog") if line.startswith("| ")]
        self.assertTrue(rows[1].startswith("| 1.3 |"),
                        "the newest changelog row is not the 1.3 amendment")
        self.assertIn("f015219a69e7", rows[1])
        old_rows = [line for line in section_lines_of(load_capsule_base(self), "Changelog")
                    if line.startswith("| ")]
        self.assertEqual(rows[2:], old_rows[1:], "an existing changelog row was changed")

    @as_assertion
    def test_only_the_eight_edits_changed(self):
        """Hunk by hunk against the 1.2 snapshot: each of the eight regions changed in
        the shape its edit allows, and a ninth region changing fails this test."""
        import yaml
        base_text = load_capsule_base(self)
        now_text = capsule_text()
        base_fm, base_body = split_frontmatter(base_text)
        now_fm, now_body = split_frontmatter(now_text)
        # Front matter: only the amendment's own fields moved, and every other line is verbatim.
        before, after = yaml.safe_load(base_fm), yaml.safe_load(now_fm)
        missing = object()
        changed = {key for key in set(before) | set(after)
                   if before.get(key, missing) != after.get(key, missing)}
        self.assertFalse(changed - FM_AMENDMENT_KEYS,
                         f"a front matter field outside the amendment changed: {sorted(changed - FM_AMENDMENT_KEYS)}")
        self.assertEqual(changed, set(FM_AMENDMENT_KEYS),
                         f"the amendment's front matter fields not changed: {sorted(set(FM_AMENDMENT_KEYS) - changed)}")

        def keep(fm: str) -> str:
            kept = []
            for line in fm.split("\n"):
                key = re.match(r"^([A-Za-z0-9_]+):", line)
                if not (key and key.group(1) in FM_AMENDMENT_KEYS):
                    kept.append(line)
            return "\n".join(kept)
        self.assertEqual(keep(base_fm), keep(now_fm),
                         "a front matter line outside the amendment's fields changed")
        # Body: same headings, and only the eight regions differ.
        old_sections, new_sections = capsule_sections(base_body), capsule_sections(now_body)
        self.assertEqual([h for h, _ in old_sections], [h for h, _ in new_sections],
                         "a section heading was added, removed or renamed")
        differing = [section_key(h) for (h, old), (_, new) in zip(old_sections, new_sections)
                     if old != new]
        self.assertEqual(sorted(differing), sorted(EDITED_SECTIONS),
                         f"the regions that changed are {sorted(differing)}; the eight edits touch "
                         f"exactly {sorted(EDITED_SECTIONS)} (a ninth region changed, or one edit is missing)")
        shape = {section_key(h): (old, new)
                 for (h, old), (_, new) in zip(old_sections, new_sections) if old != new}

        def one_line_replacements(name: str, starts: list) -> None:
            found = hunks(*shape[name])
            self.assertEqual([(tag, len(a), len(b)) for tag, a, b, _ in found],
                             [("replace", 1, 1)] * len(starts),
                             f"{name}: the edit is not {len(starts)} one-line replacement(s)")
            for (_tag, old_lines, new_lines, _i), start in zip(found, starts):
                self.assertTrue(old_lines[0].startswith(start) and new_lines[0].startswith(start),
                                f"{name}: a line other than {start!r} was rewritten")

        one_line_replacements("Capsule Kinds", ["| `meta` |"])
        one_line_replacements("Governance Rules", ["1. **New types enter by proposal",
                                                   "4. **One capsule per type"])
        one_line_replacements("Validation Checks", ["4. `capsule-filename-type-match`"])
        one_line_replacements("The Three Legs", ["`mint file --type <T>` resolves T's capsule and **refuses**"])
        # Required Frontmatter: two rows added, nothing removed.
        added = hunks(*shape["Required Frontmatter"])
        self.assertTrue(added and all(tag == "insert" for tag, *_ in added),
                        "Required Frontmatter: the edit is not pure insertion of table rows")
        rows = [line for _tag, _old, new, _i in added for line in new]
        self.assertEqual(sorted(line.split("|")[1].strip() for line in rows),
                         ["`mint_basename`", "`name`"],
                         "Required Frontmatter: the rows added are not exactly name and mint_basename")
        # Intent: one paragraph inserted.
        intent = hunks(*shape["Intent"])
        self.assertEqual([(tag, len(a)) for tag, a, _b, _i in intent], [("insert", 0)],
                         "Intent: the edit is not one insertion")
        self.assertEqual(len([line for line in intent[0][2] if line.strip()]), 1,
                         "Intent: the insertion is not one paragraph")
        # §Template: only inside the fenced scaffold.

        def parts(lines: list) -> tuple:
            start = next(i for i, line in enumerate(lines) if line.startswith("~~~markdown"))
            stop = next(i for i in range(start + 1, len(lines)) if lines[i] == "~~~")
            return lines[:start + 1], lines[start + 1:stop], lines[stop:]
        old_pre, _old_body, old_post = parts(shape["§Template"][0])
        new_pre, _new_body, new_post = parts(shape["§Template"][1])
        self.assertEqual(old_pre, new_pre, "§Template: the text before the scaffold changed")
        self.assertEqual(old_post, new_post, "§Template: the text after the scaffold changed")
        # Changelog: one row inserted at the top of the table.
        log = hunks(*shape["Changelog"])
        self.assertEqual([(tag, len(a), len(b)) for tag, a, b, _ in log], [("insert", 0, 1)],
                         "Changelog: the edit is not one row")
        old_log = shape["Changelog"][0]
        separator = next(i for i, line in enumerate(old_log) if line.startswith("|---"))
        self.assertEqual(log[0][3], separator + 1, "Changelog: the row is not at the top of the table")

    # -- the refusal half (builder B) ------------------------------------------------
    # The refusal printed for a disabled, draft or unknown type states that this
    # Studio may propose the type and names the path: the front door
    # (tropo-mint-id.py --type capsule-definition), a plant test with --output-dir on
    # the draft, and the Studio's principal locks it. Read from the real CLI.

    def refusal_studio(self) -> "Studio":
        studio = Studio("refusals", with_tools=True)
        self.addCleanup(studio.close)
        studio.add_capsule("gadget", mode="disabled", embedded=True)   # locked, never mintable
        studio.add_capsule("widget", status="draft")                   # a draft declaring a human binding
        done = studio.generate()
        self.assertEqual(done.returncode, 0, quoted(done.stderr))
        return studio

    def assert_names_the_studio_path(self, done, label: str) -> None:
        self.assertNotEqual(done.returncode, 0, f"the {label} type minted:" + quoted(done.stdout))
        err = done.stderr
        said = {
            "this Studio may propose the type": "This Studio may propose" in err,
            "the front door, tropo-mint-id.py --type capsule-definition":
                "tropo-mint-id.py --type capsule-definition" in err,
            "a plant test with --output-dir": "--output-dir agents/" in err,
            "the Studio's principal locks it": "the Studio's principal locks it" in err,
            "the caller's own --author, ready to run": f"--author {AUTHOR}" in err,
        }
        missing = [claim for claim, ok in said.items() if not ok]
        self.assertFalse(missing, f"the refusal for the {label} type does not say this Studio may propose "
                                  "the type and how; missing: " + "; ".join(missing) + quoted(err))

    @as_assertion
    def test_the_refusal_for_an_unknown_type_says_the_studio_may_propose_it(self):
        done = self.refusal_studio().mint("--type", "nosuch", "--author", AUTHOR)
        self.assert_names_the_studio_path(done, "unknown")
        self.assertIn("unknown type 'nosuch'", done.stderr, "the refusal lost its own first words")
        self.assertIn("--title nosuch", done.stderr,
                      "the refusal for an unknown type does not name it as the type to propose")

    @as_assertion
    def test_the_refusal_for_a_disabled_type_says_the_studio_may_propose_one(self):
        done = self.refusal_studio().mint("--type", "gadget", "--author", AUTHOR)
        self.assert_names_the_studio_path(done, "disabled")
        self.assertIn("mint_mode 'disabled'", done.stderr, "the refusal lost its own first words")
        self.assertIn("acme-gadget.capsule.md", done.stderr, "the refusal does not name the capsule")

    @as_assertion
    def test_the_refusal_for_a_draft_type_names_the_plant_test_and_the_lock(self):
        done = self.refusal_studio().mint("--type", "widget", "--author", AUTHOR)
        self.assert_names_the_studio_path(done, "draft")
        self.assertIn("status draft", done.stderr)
        self.assertIn(f"--type widget --author {AUTHOR} --output-dir agents/", done.stderr,
                      "the refusal for the draft does not name its own plant test")


class DraftScaffoldTemplate(unittest.TestCase):
    """The template half of AC5 (builder D): the draft capsule scaffold the front door
    stamps. The front door itself and its refusals are a later builder's class."""

    def leg(self) -> "template_leg.TemplateLeg":
        text = template_file_text(self)
        end = text.find("\n---", 4)
        capsule = ROOT / CAPSULE_REL
        version = re.search(r"^version: '([\d.]+)'", capsule.read_text(encoding="utf-8"),
                            re.MULTILINE).group(1)
        return template_leg.TemplateLeg(
            capsule_path=capsule, capsule_type="capsule-definition", capsule_version=version,
            scaffold=text, frontmatter_text=text[4:end], body_text=text[end + 4:],
            template_path=ROOT / TEMPLATE_REL, template_version="1.0", mint_mode="human")

    def stamped(self, title: str = "widget") -> str:
        return template_leg.stamp(self.leg(), uid="f0123456789a", date="2026-10-06",
                                  author="probe-p1", activation_uid=None, title=title)

    @as_assertion
    def test_it_loads_through_the_bound_loader_with_the_capsules_name(self):
        studio = Studio("scaffold-loader", real_capsules=True)
        self.addCleanup(studio.close)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, done.stderr)
        leg = template_leg.load_mint_template(studio.root, "capsule-definition")
        self.assertEqual(leg.mint_mode, "human")
        self.assertEqual(leg.template_path.name, "capsule-definition.template.md")
        self.assertEqual(leg.template_version, "1.0")
        self.assertEqual(leg.output_home, Path("vault/capsules"))
        self.assertTrue(template_leg.declares_title(leg),
                        "the front door's type name arrives as the title, so the template must take one")

    @as_assertion
    def test_it_carries_exactly_the_five_required_tokens_and_at_most_title(self):
        scaffold = template_file_text(self)
        tokens = template_leg._mint_token_names(scaffold, TEMPLATE_REL)
        self.assertEqual(template_leg.MINT_TOKEN_NAMES - tokens, set(),
                         "a required mint token does not appear in the template")
        self.assertEqual(tokens - template_leg.MINT_TOKEN_NAMES, template_leg.MINT_OPTIONAL_TOKENS & tokens,
                         "the template carries a token beyond the five required and title")
        template_leg._exact_mint_tokens(scaffold, TEMPLATE_REL)

    @as_assertion
    def test_it_stamps_a_draft_whose_frontmatter_is_valid_yaml(self):
        import yaml
        stamped = self.stamped()
        self.assertEqual(template_leg.find_stray_mint_tokens(stamped, "capsule-definition"), [],
                         "a mint token survived stamping")
        self.assertTrue(stamped.startswith("---\n"))
        fm = yaml.safe_load(stamped[4:stamped.find("\n---", 4)])
        self.assertEqual(fm["status"], "draft")
        self.assertEqual(fm["mint_mode"], "disabled")
        self.assertEqual(fm["name"], "widget", "name does not carry the type name")
        self.assertEqual(fm["title"], "widget — Capsule Definition")
        self.assertEqual(fm["type"], "capsule-definition")
        self.assertEqual(fm["capsule_kind"], "instance-type")
        self.assertEqual(fm["uid"], "f0123456789a")
        self.assertEqual(fm["owner"], "probe-p1")
        self.assertEqual(fm["created_by"], "probe-p1")
        self.assertEqual(fm["created"], "2026-10-06")
        self.assertIsNone(fm["created_by_activation_uid"])
        self.assertEqual(fm["version"], "0.1")
        self.assertEqual(str(fm["capsule_version"]), self.leg().capsule_version)
        self.assertEqual(fm["governed_by"], "8dd772a0")

    @as_assertion
    def test_it_carries_the_three_named_leg_placeholders_under_their_own_sections(self):
        found: dict = {}
        for heading, lines in capsule_sections(self.stamped()):
            for match in LEG_PLACEHOLDER_RE.finditer("\n".join(lines)):
                found.setdefault((match.group(1), match.group(2)), []).append(section_key(heading))
        self.assertEqual(found, {("schema", "1"): ["Required Frontmatter"],
                                 ("template", "2"): ["§Template"],
                                 ("verifier", "3"): ["Validation Checks"]},
                         "the three legs are not each one named placeholder under their own section")

    @as_assertion
    def test_it_suggests_neither_the_tropo_prefix_nor_a_tropo_lifecycle(self):
        import yaml
        stamped = self.stamped()
        # A prefix, not a tool name (tropo-mint-id.py, tropo-check-one) and not the
        # `.tropo-capsule` workspace directory the plant test writes under.
        prefixed = [hit for hit in re.findall(r"(?<![.\w])[Tt]ropo-[A-Za-z<][\w<>.-]*", stamped)
                    if not hit.startswith(("tropo-mint-id", "tropo-check-one"))]
        self.assertEqual(prefixed, [], "the scaffold suggests the tropo- prefix")
        fm = yaml.safe_load(stamped[4:stamped.find("\n---", 4)])
        claimed = sorted({"lifecycle_machine", "lifecycle_pairing", "meta_status_rollup",
                          "enforced_enums", "extraction_scope"} & set(fm))
        self.assertEqual(claimed, [], "the scaffold claims a Tropo lifecycle or Tropo distribution")

    @as_assertion
    def test_its_sections_are_the_capsule_definitions_own_required_sections(self):
        required = re.findall(r"^\d+\. `## (.+?)`", "\n".join(
            section_lines_of(capsule_text(), "Required Body Sections")), re.MULTILINE)
        self.assertEqual(len(required), 9, f"the capsule's own section list changed: {required}")
        headings = [section_key(h) for h, _lines in capsule_sections(template_file_text(self))[1:]]
        self.assertEqual(headings, required,
                         "the scaffold's sections are not the capsule's Required Body Sections, in order")

    @as_assertion
    def test_the_capsule_declares_its_binding_and_the_registry_lists_it_human(self):
        import yaml
        raw = (ROOT / TEMPLATE_REL)
        self.assertTrue(raw.is_file(), f"the template is missing at {TEMPLATE_REL}")
        fm = yaml.safe_load(split_frontmatter(capsule_text())[0])
        self.assertEqual(fm.get("name"), "capsule-definition",
                         "the bound-template loader requires the capsule to declare its own name")
        self.assertEqual(fm.get("mint_mode"), "human")
        self.assertEqual(fm.get("mint_template"), TEMPLATE_REL)
        self.assertEqual(fm.get("mint_template_version"), "1.0")
        self.assertEqual(fm.get("mint_template_sha256"), hashlib.sha256(raw.read_bytes()).hexdigest(),
                         "the declared template hash is not the template file's sha256")
        self.assertEqual(fm.get("mint_output_home"), "vault/capsules")
        self.assertEqual(fm.get("mint_basename"), "capsule")
        registry = json.loads((ROOT / "vault" / "capsules" / "mint-registry.json").read_text(encoding="utf-8"))
        row = registry_rows(registry)["capsule-definition"]
        self.assertEqual(row["mint_mode"], "human", "the registry does not list capsule-definition as human")
        for field in template_leg.MINT_BINDING_FIELDS:
            self.assertEqual(str(row.get(field)), str(fm.get(field)), f"registry {field} differs from the capsule")
        self.assertEqual(row["capsule_version"], "1.3")
        current = run_tool(TOOLS, "tropo-generate-mint-registry.py", "--vault-path", str(ROOT), "--check")
        self.assertEqual(current.returncode, 0,
                         f"the committed registry is not current: {current.stdout} {current.stderr}")

    @as_assertion
    def test_reading_it_as_the_verifier_moves_no_shipped_capsules_verdict(self):
        """The capsule-definition verifier now reads the bound companion. The scaffold's
        section placeholders keep their conditional form, so that no shipped capsule
        record gains or loses a generic finding (the same 71 verdicts as the embedded leg)."""
        import tempfile as _tempfile
        old_copy = Path(_tempfile.mkdtemp(prefix="studio-types-v11-")) / "tropo-capsule-definition.capsule.md"
        self.addCleanup(shutil.rmtree, old_copy.parent, True)
        old_copy.write_text(load_capsule_base(self), encoding="utf-8")
        old_leg = template_leg._embedded_leg(old_copy, "capsule-definition")
        studio = Studio("scaffold-verdicts", real_capsules=True)
        self.addCleanup(studio.close)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, done.stderr)
        new_leg = template_leg.load_verifier_template(studio.root, "capsule-definition")
        self.assertIsNotNone(new_leg.template_path,
                             "the verifier does not read the bound companion template")
        self.assertEqual(new_leg.template_path.name, "capsule-definition.template.md")
        checked, moved = 0, []
        for path in sorted(studio.capsules.glob("*.capsule.md")):
            text = path.read_text(encoding="utf-8")
            try:
                governed_type = template_leg._frontmatter_mapping(text, path).get("type")
            except template_leg.TemplateLegError:
                continue
            if governed_type != "capsule-definition":
                continue
            checked += 1
            if (template_leg.generic_instance_findings(old_leg, text, entry_type="capsule-definition")
                    != template_leg.generic_instance_findings(new_leg, text, entry_type="capsule-definition")):
                moved.append(path.name)
        self.assertGreaterEqual(checked, 60, f"only {checked} shipped capsule records were compared")
        self.assertEqual(moved, [], "the generic verdict moved for shipped capsule records: "
                                    + ", ".join(moved))


# =============================== AC3, AC4, AC5 (and AC7's refusals, above) =========
# Builder B. The draft gate: a capsule's declared mint mode holds only at its
# principal's lock (status locked, or active for a tropo- capsule; a Studio capsule's
# lock is also recorded, locked_by and locked_at). The plant path: a DRAFT's one
# scratch instance, its binding read from the capsule itself. The front door:
# tropo-mint-id.py --type capsule-definition writes a draft capsule under the
# Studio's own prefix, never tropo-, and check-one names each leg still unfilled.
# Every scenario runs the real CLI in a scratch Studio that carries its own tools.

AUTHOR = "probe-p1"
WORKSPACE = "agents/probe/.tropo-capsule/workspace/plant"


def tool_studio(case: unittest.TestCase, label: str, **kwargs) -> Studio:
    studio = Studio(label, with_tools=True, **kwargs)
    case.addCleanup(studio.close)
    return studio


def make_ready(case: unittest.TestCase, studio: Studio) -> None:
    """Regenerate the registry and build the index (genesis writes the identity manifest)."""
    done = studio.generate()
    case.assertEqual(done.returncode, 0, "the generator refused:" + quoted(done.stderr))
    built = studio.rebuild_index()
    case.assertEqual(built.returncode, 0, quoted(built.stdout) + quoted(built.stderr))


def written_state(studio: Studio) -> dict:
    """What a mint that writes nothing real must leave byte-identical: every governed
    file, the index surfaces and the mint registry."""
    state = {}
    files = studio.root / "vault" / "files"
    for path in sorted(files.rglob("*")):
        if path.is_file():
            state[path.relative_to(studio.root).as_posix()] = path.read_bytes()
    for path in [*sorted((studio.root / "vault").glob("00-*")), studio.capsules / "mint-registry.json"]:
        if path.is_file():
            state[path.relative_to(studio.root).as_posix()] = path.read_bytes()
    return state


def index_uids(studio: Studio) -> set:
    path = studio.root / "vault" / "00-index.jsonl"
    return {json.loads(line).get("uid") for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()} if path.is_file() else set()


#: The SQLite tables an index write derives for one uid, and the column that names it.
INDEX_TABLES = (("entries", "uid"), ("edges", "src_uid"), ("entries_fts", "uid"),
                ("index_observations", "src_uid"))


def index_rows_for(studio: Studio, uid: str) -> dict:
    """Every row the index holds for `uid`, as written: its line on each JSONL surface
    (the bytes, never a re-serialization) and its rows in each SQLite table. A table the
    image does not have reads as no rows, and says so."""
    rows: dict = {}
    for name in ("00-index.jsonl", "00-archive-index.jsonl"):
        path = studio.root / "vault" / name
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        rows[name] = [line for line in text.splitlines() if line.strip() and json.loads(line).get("uid") == uid]
    image = studio.root / "vault" / "00-index.sqlite"
    conn = sqlite3.connect(f"file:{image}?mode=ro", uri=True)
    try:
        for table, column in INDEX_TABLES:
            try:
                rows[table] = sorted(conn.execute(f"SELECT * FROM {table} WHERE {column} = ?", (uid,)).fetchall())
            except sqlite3.OperationalError as exc:
                rows[table] = f"no table ({exc})"
    finally:
        conn.close()
    return rows


def incremental_writes(studio: Studio) -> int:
    """The index's writes since its last full rebuild (the dirty counter): an incremental
    write adds one, a full rebuild resets it to 0."""
    path = studio.root / ".tropo-studio" / "dirty-counter.json"
    return int(json.loads(path.read_text(encoding="utf-8"))["writes_since_full_rebuild"]) if path.is_file() else 0


def rebuild_only(studio: Studio, uid: str):
    """`tropo-rebuild-index.py --only <uid>`, the one incremental door, through its CLI."""
    return run_tool(studio.tools, "tropo-rebuild-index.py", "--only", uid, "--vault-path", str(studio.root),
                    cwd=studio.root)


def load_studio_minter(studio: Studio):
    """The scratch Studio's own tropo-mint-id.py, loaded in-process (its VAULT_ROOT is that Studio)."""
    name = f"studio_types_minter_{abs(hash(str(studio.root)))}"
    spec = importlib.util.spec_from_file_location(name, studio.tools / "tropo-mint-id.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class DraftsDoNotMint(unittest.TestCase):
    """AC3: a draft or retired capsule mints no instance, and a new Studio type needs
    its principal's lock. A row takes its capsule's declared mint mode only at status
    locked, or active for a tropo- capsule; a Studio capsule's lock is also recorded
    (locked_by and locked_at). Otherwise the row is disabled, carrying mint_blocked only
    where a mode was declared, and the mint refuses naming the capsule, its status and
    the way forward (a retired capsule is offered no plant cure)."""

    def gated_studio(self, label: str) -> Studio:
        studio = tool_studio(self, label)
        studio.add_capsule("widget", status="draft")                   # a draft declaring a human binding
        studio.add_capsule("relic", status="retired")                  # retired, still declaring its binding
        studio.add_capsule("sketch", status="draft", mode="disabled", embedded=True,
                           locked_by=None, locked_at=None)             # a draft declaring no mode
        studio.add_capsule("sound")                                    # locked, the lock recorded: it mints
        studio.add_capsule("handmade", status="active")                # hand-written active, lock fields and all
        studio.add_capsule("unsigned", locked_by=None, locked_at=None)  # locked, the lock not recorded
        studio.add_capsule("compat", prefix="tropo", status="active",
                           locked_by=None, locked_at=None)             # Tropo's active: compatibility
        make_ready(self, studio)
        return studio

    @as_assertion
    def test_a_row_takes_the_declared_mode_only_at_the_principals_lock(self):
        rows = registry_rows(self.gated_studio("rows").registry())
        binding = set(template_leg.MINT_BINDING_FIELDS)
        for name, reason in (("widget", "capsule status draft"), ("relic", "capsule status retired"),
                             ("handmade", "capsule status active"),
                             ("unsigned", "capsule status locked without locked_by and locked_at")):
            row = rows[name]
            self.assertEqual(row["mint_mode"], "disabled",
                             f"the {name} row mints ({row['mint_mode']}): the draft gate does not read its "
                             f"capsule's status ({reason})")
            self.assertEqual(row.get("mint_blocked"), reason, f"the {name} row's mint_blocked: {row}")
            self.assertFalse(binding & set(row), f"the disabled {name} row still carries a binding: {row}")
        self.assertEqual(rows["sketch"]["mint_mode"], "disabled")
        self.assertNotIn("mint_blocked", rows["sketch"],
                         "mint_blocked on a draft that declares no mode (AC1 (c) does not allow it)")
        for name in ("sound", "compat"):
            self.assertEqual(rows[name]["mint_mode"], "human", f"{name} stopped minting")
            self.assertNotIn("mint_blocked", rows[name])
            self.assertLessEqual(binding, set(rows[name]))

    @as_assertion
    def test_the_mint_refuses_a_draft_naming_its_capsule_its_status_and_the_way_forward(self):
        studio = self.gated_studio("draft")
        before = written_state(studio)
        done = studio.mint("--type", "widget", "--author", AUTHOR)
        self.assertNotEqual(done.returncode, 0,
                            "the draft widget minted a record in vault/files: the draft gate ignores the "
                            "capsule's status:" + quoted(done.stdout))
        self.assertEqual(written_state(studio), before, "a refused mint of the draft widget wrote something")
        err = done.stderr
        said = {
            "its capsule": "vault/capsules/acme-widget.capsule.md" in err,
            "its status": "status draft" in err,
            "fill the three legs": "three legs" in err,
            "the plant test": f"--type widget --author {AUTHOR} --output-dir agents/" in err,
            "the Studio's principal locks it": "the Studio's principal locks it" in err,
        }
        missing = [claim for claim, ok in said.items() if not ok]
        self.assertFalse(missing, "the refusal for the draft widget does not name: " + ", ".join(missing)
                         + quoted(err))

    @as_assertion
    def test_a_retired_capsule_mints_nothing_and_is_offered_no_plant_cure(self):
        studio = self.gated_studio("retired")
        before = written_state(studio)
        done = studio.mint("--type", "relic", "--author", AUTHOR)
        self.assertNotEqual(done.returncode, 0, "the retired relic minted a new record:" + quoted(done.stdout))
        self.assertEqual(written_state(studio), before)
        self.assertNotIn("--output-dir", done.stderr,
                         "the refusal for the retired relic offers the plant route:" + quoted(done.stderr))
        self.assertIn("vault/capsules/acme-relic.capsule.md", done.stderr)
        self.assertIn("status retired", done.stderr)
        self.assertIn("no new instance", done.stderr)

    @as_assertion
    def test_a_studio_capsule_mints_only_on_its_principals_recorded_lock(self):
        studio = self.gated_studio("authority")
        before = written_state(studio)
        handmade = studio.mint("--type", "handmade", "--author", AUTHOR)
        self.assertNotEqual(handmade.returncode, 0,
                            "the hand-written active Studio capsule handmade minted: active replaced the "
                            "principal's lock:" + quoted(handmade.stdout))
        self.assertIn("status active", handmade.stderr)
        self.assertIn("tropo- capsule", handmade.stderr,
                      "the refusal does not say active is accepted only for a tropo- capsule")
        unsigned = studio.mint("--type", "unsigned", "--author", AUTHOR)
        self.assertNotEqual(unsigned.returncode, 0,
                            "a Studio capsule locked without locked_by and locked_at minted:" + quoted(unsigned.stdout))
        self.assertIn("locked_by", unsigned.stderr)
        self.assertEqual(written_state(studio), before)
        for name in ("sound", "compat"):
            done = studio.mint("--type", name, "--author", AUTHOR)
            self.assertEqual(done.returncode, 0, f"{name} no longer mints:" + quoted(done.stderr))
            uid = done.stdout.strip().splitlines()[0].strip()
            self.assertTrue((studio.root / "vault" / "files" / f"{uid}.md").is_file(), quoted(done.stderr))

    @as_assertion
    def test_list_types_names_only_the_types_that_mint(self):
        listed = self.gated_studio("list").mint("--list-types")
        self.assertEqual(listed.returncode, 0, quoted(listed.stderr))
        names = set(listed.stdout.split())
        self.assertLessEqual({"sound", "compat"}, names)
        self.assertEqual(names & {"widget", "relic", "sketch", "handmade", "unsigned"}, set(),
                         "--list-types lists a type that does not mint")


class DraftPlantTestRuns(unittest.TestCase):
    """AC4: a draft's plant test runs, and only a draft's. With an explicit
    --output-dir the mint reads a DRAFT capsule's binding from the capsule itself (its
    disabled row carries none), runs every existing check, and stamps one instance in
    the agent's workspace: no file in vault/files, no index row. The type does not
    become ordinarily mintable, and every birth caller refuses the draft."""

    def plant_studio(self, label: str) -> Studio:
        studio = tool_studio(self, label)
        studio.add_capsule("widget", status="draft")
        studio.add_capsule("relic", status="retired")
        studio.add_capsule("sketch", status="draft", mode="disabled", embedded=True,
                           locked_by=None, locked_at=None)
        studio.add_capsule("engine", status="draft", mode="system-only")
        make_ready(self, studio)
        return studio

    def plant(self, studio: Studio, type_name: str, output_dir: str = WORKSPACE):
        return studio.mint("--type", type_name, "--author", AUTHOR, "--output-dir", output_dir)

    def workspace_files(self, studio: Studio) -> list:
        agents = studio.root / "agents"
        return sorted(p.relative_to(studio.root).as_posix() for p in agents.rglob("*") if p.is_file()) \
            if agents.is_dir() else []

    @as_assertion
    def test_the_plant_test_stamps_one_instance_into_scratch_and_nothing_real(self):
        studio = self.plant_studio("plant")
        before = written_state(studio)
        done = self.plant(studio, "widget")
        self.assertEqual(done.returncode, 0,
                         "the plant test for the draft widget failed to load its template:" + quoted(done.stderr))
        self.assertEqual(written_state(studio), before,
                         "the plant test wrote into vault/files, the index or the registry: the "
                         "untouched-canonical assertion fails")
        uid = done.stdout.strip().splitlines()[0].strip()
        self.assertNotIn(uid, index_uids(studio), "the plant test wrote an index row")
        planted = studio.root / WORKSPACE / f"{uid}.md"
        self.assertTrue(planted.is_file(), f"no planted instance at {planted}:" + quoted(done.stderr))
        self.assertIn(str(planted), done.stderr, "the plant test does not print where it stamped")
        text = planted.read_text(encoding="utf-8")
        self.assertIn("type: widget", text)
        self.assertIn(f"uid: '{uid}'", text)
        self.assertIn("<!-- REQUIRED: the customer this record is about -->", text)
        self.assertEqual(self.workspace_files(studio), [f"{WORKSPACE}/{uid}.md"])
        # The type does not become ordinarily mintable.
        again = studio.mint("--type", "widget", "--author", AUTHOR)
        self.assertNotEqual(again.returncode, 0, "after its plant test the draft widget mints ordinarily")
        self.assertEqual(written_state(studio), before)
        self.assertNotIn("widget", studio.mint("--list-types").stdout.split())

    @as_assertion
    def test_the_plant_binding_is_read_from_the_draft_capsule(self):
        studio = self.plant_studio("binding")
        row = registry_rows(studio.registry())["widget"]
        self.assertEqual(set(template_leg.MINT_BINDING_FIELDS) & set(row), set(),
                         "the draft's disabled row carries a binding")
        leg = template_leg.load_scratch_template(studio.root, "widget")
        self.assertEqual(leg.capsule_path.name, "acme-widget.capsule.md")
        self.assertEqual(leg.template_path.name, "acme-widget.template.md",
                         "the plant test for the draft widget failed to load its template from the capsule")
        self.assertEqual(leg.template_version, "1.0")
        self.assertEqual(leg.output_home, Path("vault/files"))
        self.assertEqual(leg.mint_mode, "human")
        self.assertRaises(template_leg.TemplateLegError, template_leg.load_mint_template, studio.root, "widget")

    @as_assertion
    def test_every_existing_check_still_runs_on_the_plant_path(self):
        studio = self.plant_studio("checks")
        # A draft whose companion carries a token outside the fixed set; its row is
        # disabled, so the registry still builds and the plant path must refuse it.
        studio.add_capsule("tokens", status="draft")
        template = studio.capsules / "templates" / "acme-tokens.template.md"
        capsule = studio.capsules / "acme-tokens.capsule.md"
        old_sha = hashlib.sha256(template.read_bytes()).hexdigest()
        template.write_text(template.read_text(encoding="utf-8") + "\ncolour: <<MINT:colour>>\n", encoding="utf-8")
        capsule.write_text(capsule.read_text(encoding="utf-8").replace(
            old_sha, hashlib.sha256(template.read_bytes()).hexdigest()), encoding="utf-8")
        self.assertEqual(studio.generate().returncode, 0, "a draft's broken companion stopped the registry")
        before = written_state(studio)
        outcomes = {}
        for out, phrase in (("vault/files", "agents/<agent>/.tropo-capsule/workspace"),
                            ("agents/probe/notes", "agents/<agent>/.tropo-capsule/workspace"),
                            ("../outside", "may not contain '..'"),
                            (str(studio.root.parent / "elsewhere"), "inside the Studio root")):
            outcomes[f"--output-dir {out}"] = (self.plant(studio, "widget", out), phrase)
        outcomes["a system-only draft"] = (self.plant(studio, "engine"), "system-only")
        outcomes["an unknown mint token"] = (self.plant(studio, "tokens"), "mint token")
        companion = studio.capsules / "templates" / "acme-widget.template.md"
        original = companion.read_bytes()
        companion.write_bytes(original + b"\nan edit the capsule's declared sha256 does not know\n")
        outcomes["a drifted companion"] = (self.plant(studio, "widget"), "hash")
        companion.write_bytes(original)
        failures = []
        for label, (done, phrase) in outcomes.items():
            if done.returncode == 0:
                failures.append(f"{label}: the plant path stamped anyway")
            elif phrase not in done.stderr:
                failures.append(f"{label}: refused without naming {phrase!r}:" + quoted(done.stderr, 400))
        self.assertEqual(failures, [], "an existing check no longer runs on the plant path:\n" + "\n".join(failures))
        self.assertEqual(written_state(studio), before)
        self.assertEqual(self.workspace_files(studio), [])

    @as_assertion
    def test_the_plant_path_refuses_a_retired_capsule(self):
        studio = self.plant_studio("retired")
        before = written_state(studio)
        done = self.plant(studio, "relic")
        self.assertNotEqual(done.returncode, 0,
                            "the plant path accepted the retired relic and stamped an instance:" + quoted(done.stderr))
        self.assertEqual(self.workspace_files(studio), [], "the plant path accepted the retired relic")
        self.assertIn("status retired", done.stderr)
        self.assertNotIn("--output-dir agents/", done.stderr, "a retired capsule is offered a plant test")
        self.assertEqual(written_state(studio), before)

    @as_assertion
    def test_the_plant_path_refuses_a_draft_that_declares_no_template(self):
        studio = self.plant_studio("notemplate")
        done = self.plant(studio, "sketch")
        self.assertNotEqual(done.returncode, 0, "a draft declaring no template was plant-tested")
        self.assertIn("acme-sketch.capsule.md", done.stderr)
        self.assertIn("no template", done.stderr, "a draft declaring no template was refused without its "
                                                  "named cause:" + quoted(done.stderr))
        self.assertEqual(self.workspace_files(studio), [])

    @as_assertion
    def test_the_roadmap_list_and_scope_callers_refuse_a_draft(self):
        """The three other birth callers: tropo-roadmap.py (prepare_birth for its
        roadmap, then for its task), tropo-list.py and tropo-scope.py (mint_file). None
        of them takes an --output-dir, so each must simply refuse a draft."""
        studio = tool_studio(self, "callers", real_capsules=True,
                             extra_tools=("tropo-roadmap.py", "tropo-list.py", "tropo-scope.py"))
        roadmap_capsule = studio.capsules / "tropo-roadmap.capsule.md"
        locked_roadmap = roadmap_capsule.read_bytes()
        for name in ("roadmap", "task", "list"):
            studio.set_status(studio.capsules / f"tropo-{name}.capsule.md", "draft")
        studio.add_principal()
        make_ready(self, studio)

        def roadmap_add():
            return run_tool(studio.tools, "tropo-roadmap.py", "--studio-root", str(studio.root), "add",
                            "Ship the thing", "--release", "1.0", "--as", PRINCIPAL, "--no-render",
                            cwd=studio.root)

        failures = []

        def expect_refusal(label, done, capsule, before):
            said = done.stdout + done.stderr
            if done.returncode == 0:
                failures.append(f"{label} minted the draft {capsule}:" + quoted(said, 400))
            elif capsule not in said or "status draft" not in said:
                failures.append(f"{label} refused without naming {capsule} and its draft status:" + quoted(said, 600))
            if written_state(studio) != before:
                failures.append(f"{label} wrote into vault/files, the index or the registry")

        before = written_state(studio)
        expect_refusal("tropo-roadmap.py add (its roadmap's birth)", roadmap_add(),
                       "tropo-roadmap.capsule.md", before)
        expect_refusal("tropo-list.py new",
                       run_tool(studio.tools, "tropo-list.py", "new", "--title", "A list", "--as", PRINCIPAL,
                                cwd=studio.root), "tropo-list.capsule.md", before)
        expect_refusal("tropo-scope.py --new task",
                       run_tool(studio.tools, "tropo-scope.py", "--root", str(studio.root), "--new", "task",
                                "--author", AUTHOR, "--title", "A task", "--as", AUTHOR, "--json",
                                cwd=studio.root), "tropo-task.capsule.md", before)
        # The roadmap's second birth (its task) once the roadmap capsule is locked again.
        roadmap_capsule.write_bytes(locked_roadmap)
        self.assertEqual(studio.generate().returncode, 0)
        before = written_state(studio)
        expect_refusal("tropo-roadmap.py add (its task's birth)", roadmap_add(), "tropo-task.capsule.md", before)
        self.assertEqual(failures, [], "a birth caller does not refuse a draft:\n" + "\n".join(failures))

    @as_assertion
    def test_the_birth_seam_the_callers_share_honours_the_plant_path(self):
        """prepare_birth is the seam tropo-roadmap.py composes its births through: with an
        explicit output_dir a draft prepares a scratch birth (writing nothing), and
        without one it refuses."""
        studio = self.plant_studio("seam")
        minter = load_studio_minter(studio)
        before = written_state(studio)
        prepared = minter.prepare_birth("widget", author=AUTHOR, output_dir=studio.root / WORKSPACE,
                                        studio_root=studio.root)
        self.assertTrue(prepared.is_scratch)
        self.assertEqual(prepared.path.parent, (studio.root / WORKSPACE).resolve())
        self.assertIn("type: widget", prepared.text)
        self.assertFalse(prepared.path.exists(), "prepare_birth wrote the scratch instance")
        with self.assertRaises(template_leg.TemplateLegError):
            minter.prepare_birth("widget", author=AUTHOR, studio_root=studio.root)
        self.assertEqual(written_state(studio), before)


class FrontDoorScaffoldsADraft(unittest.TestCase):
    """AC5: the front door scaffolds a draft capsule, honestly.
    tropo-mint-id.py --type capsule-definition --title <type-name> --author <slug>
    writes vault/capsules/<prefix>-<type-name>.capsule.md (the prefix is the slug of the
    identity manifest's entity_name, or --prefix; never tropo, in any case), a draft
    with mint_mode disabled and the three legs as named placeholders, regenerates the
    registry and prints the next commands. check-one passes its structure and names
    each leg still unfilled. Every other type's output name is unchanged."""

    def door_studio(self, label: str, *, entity: str | None = "Acme Labs", **kwargs) -> Studio:
        studio = tool_studio(self, label, **kwargs)
        make_ready(self, studio)
        if entity is not None:
            named = studio.mint("--set-entity-name", entity)
            self.assertEqual(named.returncode, 0, quoted(named.stderr))
        return studio

    def scaffold(self, studio: Studio, *args: str):
        return studio.mint("--type", "capsule-definition", "--author", AUTHOR, *args)

    def capsule_files(self, studio: Studio) -> list:
        return sorted(p.name for p in studio.capsules.glob("*.capsule.md"))

    @as_assertion
    def test_the_front_door_writes_a_draft_capsule_under_the_studios_prefix(self):
        studio = self.door_studio("door")
        files_before = {k: v for k, v in written_state(studio).items() if k.startswith("vault/files/")}
        done = self.scaffold(studio, "--title", "widget")
        self.assertEqual(done.returncode, 0, "the front door refused:" + quoted(done.stderr))
        uid = done.stdout.strip().splitlines()[0].strip()
        rel = "vault/capsules/acme-labs-widget.capsule.md"
        capsule = studio.root / rel
        self.assertTrue(capsule.is_file(), f"the front door did not write {rel}: {self.capsule_files(studio)}"
                                           + quoted(done.stderr))
        fm = _capsule_frontmatter(studio.root, rel)
        for field, value in (("uid", uid), ("name", "widget"), ("type", "capsule-definition"),
                             ("status", "draft"), ("mint_mode", "disabled"), ("capsule_kind", "instance-type")):
            self.assertEqual(fm.get(field), value, f"the scaffold's {field}")
        self.assertTrue(gp.is_governed_uid_shape(uid), f"not a fresh governed uid: {uid!r}")
        legs = sorted(m.group(1) for m in LEG_PLACEHOLDER_RE.finditer(capsule.read_text(encoding="utf-8")))
        self.assertEqual(legs, ["schema", "template", "verifier"], "the three legs are not named placeholders")
        self.assertEqual({k: v for k, v in written_state(studio).items() if k.startswith("vault/files/")},
                         files_before, "the front door wrote into vault/files")
        current = studio.generate("--check")
        self.assertEqual(current.returncode, 0, "the front door did not regenerate the mint registry:"
                         + quoted(current.stdout + current.stderr))
        self.assertEqual(registry_rows(studio.registry())["widget"], {
            "type": "widget", "mint_mode": "disabled", "capsule_path": rel, "capsule_version": "0.1",
            "capsule_sha256": hashlib.sha256(capsule.read_bytes()).hexdigest()})
        found = template_leg.effective_capsule(studio.root, "widget")
        self.assertEqual((found.rel, found.origin, found.status), (rel, template_leg.ORIGIN_STUDIO, "draft"))
        err = done.stderr
        said = {"regenerate the registry": "tropo-generate-mint-registry.py" in err,
                "plant-test it": f"--type widget --author {AUTHOR} --output-dir agents/" in err,
                "the principal locks it": "principal" in err and "locked_by" in err and "locked_at" in err,
                "check-one names each leg": "tropo-check-one.py" in err}
        missing = [step for step, ok in said.items() if not ok]
        self.assertFalse(missing, "the front door does not print the next commands: " + "; ".join(missing)
                         + quoted(err))
        # f015a39b7c1d: the front door indexes the capsule itself, so no FULL rebuild is a step. The one
        # mention allowed is the single-record refresh after the principal's lock (A211's ruling on F1:
        # the lock is a hand edit, so the capsule's index row stays draft until `--only <uid>` runs).
        mentions = re.findall(r"tropo-rebuild-index\.py[^\n]*", err)
        stray = [m for m in mentions if not re.match(rf"tropo-rebuild-index\.py --only {uid}(?![0-9a-f])", m)]
        self.assertEqual(stray, [], "the front door still prints a full index rebuild as a step:" + quoted(err))
        self.assertEqual(len(mentions), 1, f"the front door names the index refresh {len(mentions)} times, not once:"
                         + quoted(err))
        refused = studio.mint("--type", "widget", "--author", AUTHOR)
        self.assertNotEqual(refused.returncode, 0, "the fresh scaffold mints records")

    @as_assertion
    def test_the_front_door_into_scratch_writes_nothing_canonical(self):
        studio = self.door_studio("doorscratch")
        capsules, before = self.capsule_files(studio), written_state(studio)
        done = self.scaffold(studio, "--title", "widget", "--output-dir", WORKSPACE)
        self.assertEqual(done.returncode, 0, quoted(done.stderr))
        self.assertTrue((studio.root / WORKSPACE / "acme-labs-widget.capsule.md").is_file(), quoted(done.stderr))
        self.assertEqual(self.capsule_files(studio), capsules)
        self.assertEqual(written_state(studio), before)

    @as_assertion
    def test_the_prefix_is_the_entity_names_or_prefix_and_never_tropo(self):
        studio = self.door_studio("prefix")
        done = self.scaffold(studio, "--title", "gadget", "--prefix", "acme")
        self.assertEqual(done.returncode, 0, quoted(done.stderr))
        self.assertTrue((studio.capsules / "acme-gadget.capsule.md").is_file(), self.capsule_files(studio))
        files, before = self.capsule_files(studio), written_state(studio)
        for prefix in ("tropo", "Tropo", "TROPO", "tropo-labs"):
            done = self.scaffold(studio, "--title", "thing", "--prefix", prefix)
            written = sorted(set(self.capsule_files(studio)) - set(files))
            self.assertEqual(written, [], f"the front door let the reserved prefix {prefix!r} through: it wrote "
                                          f"{written}, a file an upgrade would overwrite")
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("Tropo's", done.stderr, f"the refusal of {prefix!r} does not say the prefix is Tropo's")
            self.assertIn("--prefix", done.stderr)
        for prefix in ("../escape", "two words", "a/b"):
            done = self.scaffold(studio, "--title", "thing", "--prefix", prefix)
            self.assertNotEqual(done.returncode, 0, f"the prefix {prefix!r} was accepted")
            self.assertEqual(sorted(set(self.capsule_files(studio)) - set(files)), [])
        self.assertEqual(written_state(studio), before)

    @as_assertion
    def test_the_front_door_refuses_a_tropo_type_a_taken_name_and_an_existing_file(self):
        studio = self.door_studio("names")
        studio.add_capsule("gizmo", prefix="tropo", mode="disabled", embedded=True,
                           locked_by=None, locked_at=None)
        studio.add_capsule("case", prefix="beta", mode="disabled", embedded=True)
        # A file at the name the front door would write that declares no type.
        studio.write("vault/capsules/acme-labs-thing.capsule.md",
                     "---\nuid: 'b0b0b0b0'\ntype: capsule-definition\nversion: '0.1'\nstatus: draft\n---\n\n"
                     "# a capsule that names no type\n")
        self.assertEqual(studio.generate().returncode, 0)
        files, before = self.capsule_files(studio), written_state(studio)
        failures = []
        for label, args, phrase in (
                ("a Tropo type's name", ("--title", "gizmo"), "tropo-gizmo.capsule.md"),
                ("the capsule of capsules' own name", ("--title", "capsule-definition"),
                 "tropo-capsule-definition.capsule.md"),
                ("a name another Studio capsule declares", ("--title", "case"), "beta-case.capsule.md"),
                ("an existing file", ("--title", "thing"), "already exists"),
                ("a title that is not a type name", ("--title", "Widget Thing"), "not a type name"),
                ("no title", (), "--title")):
            done = self.scaffold(studio, *args)
            if done.returncode == 0:
                failures.append(f"{label}: the front door wrote a capsule")
            elif phrase not in done.stderr:
                failures.append(f"{label}: refused without naming {phrase!r}:" + quoted(done.stderr, 400))
        self.assertEqual(failures, [], "the front door accepts what it must refuse:\n" + "\n".join(failures))
        self.assertEqual(self.capsule_files(studio), files)
        self.assertEqual(written_state(studio), before)

    @as_assertion
    def test_an_entity_name_that_gives_no_usable_prefix_asks_for_prefix(self):
        """The spec's open point, measured: genesis defaults entity_name to the Studio
        FOLDER NAME, so a manifest always carries one; the refusal asking for --prefix
        fires for a name that slugs to the reserved prefix or to nothing."""
        for index, (folder, reason) in enumerate((("tropo", "Tropo's"), ("Tropo", "Tropo's"),
                                                  ("___", "entity_name"))):
            studio = self.door_studio(f"entity{index}", entity=None, name=folder)
            manifest = (studio.root / ".tropo" / "studio-identity.md").read_text(encoding="utf-8")
            import yaml
            entity = yaml.safe_load(manifest[4:manifest.find("\n---", 4)]).get("entity_name")
            self.assertEqual(entity, folder, "genesis did not default entity_name to the folder name")
            done = self.scaffold(studio, "--title", "widget")
            self.assertNotEqual(done.returncode, 0,
                                f"the front door wrote a capsule in a Studio folder named {folder!r} with no "
                                f"usable prefix: {self.capsule_files(studio)}")
            self.assertIn("--prefix", done.stderr, "the refusal does not ask for --prefix:" + quoted(done.stderr))
            self.assertIn(reason, done.stderr)
            self.assertEqual([f for f in self.capsule_files(studio) if f.endswith("-widget.capsule.md")], [])
            ok = self.scaffold(studio, "--title", "widget", "--prefix", "acme")
            self.assertEqual(ok.returncode, 0, quoted(ok.stderr))
            self.assertTrue((studio.capsules / "acme-widget.capsule.md").is_file())

    @as_assertion
    def test_check_one_names_each_unfilled_leg_of_the_fresh_scaffold(self):
        studio = self.door_studio("legs")
        done = self.scaffold(studio, "--title", "widget")
        self.assertEqual(done.returncode, 0, quoted(done.stderr))
        uid = done.stdout.strip().splitlines()[0].strip()
        first = studio.check_one(uid)   # straight after the scaffold: no full rebuild (f015a39b7c1d)
        out = first.stdout
        self.assertEqual(first.returncode, 1, quoted(out + first.stderr))
        for leg, n in (("schema", 1), ("template", 2), ("verifier", 3)):
            self.assertTrue(any("INCOMPLETE-LEG" in line and f"leg {leg} ({n} of 3)" in line
                                for line in out.splitlines()),
                            f"check-one reads the fresh scaffold's leg {leg} ({n} of 3) as complete:" + quoted(out))
        structural = [line for line in out.splitlines() if any(kind in line for kind in (
            "STAMPED-YAML", "STAMPED-IDENTITY", "INVALID-ENUM", "CAPSULE-VERSION", "MISSING-SECTION",
            "MALFORMED-MINT", "TEMPLATE-BINDING", "CAPSULE-FILENAME", "INSTANCE-PATH"))]
        self.assertEqual(structural, [], "the fresh scaffold fails a structure check")
        capsule = studio.capsules / "acme-labs-widget.capsule.md"
        legs_filled = LEG_PLACEHOLDER_RE.sub(lambda m: f"The {m.group(1)} leg, written in full.",
                                             capsule.read_text(encoding="utf-8"))
        capsule.write_text(legs_filled, encoding="utf-8")
        self.assertEqual(studio.generate().returncode, 0)   # its bytes changed: the mint refuses a stale registry
        second = studio.check_one(uid)
        self.assertEqual([line for line in second.stdout.splitlines() if "INCOMPLETE-LEG" in line], [],
                         "a capsule with its three legs filled still reports an unfilled leg")
        self.assertTrue([line for line in second.stdout.splitlines() if "INCOMPLETE" in line],
                        "the other required placeholders are no longer reported:" + quoted(second.stdout))
        capsule.write_text(re.sub(r"<!--\s*REQUIRED[^\n]*?-->", "Written in full.", legs_filled),
                           encoding="utf-8")
        self.assertEqual(studio.generate().returncode, 0)
        third = studio.check_one(uid)
        self.assertEqual(third.returncode, 0, "a capsule with its legs and sections filled does not pass:"
                         + quoted(third.stdout + third.stderr))
        self.assertNotIn("SKIP", third.stdout)

    @as_assertion
    def test_straight_after_the_scaffold_check_one_and_the_collision_check_see_it(self):
        """Metis G151's witness (review 342 item 1; f015a39b7c1d, Argus A211's disposition of
        2026-10-07). Scaffold through the real CLI; then at once, with no full rebuild,
        check-one names each unfilled leg (exit 1 with the three INCOMPLETE-LEG findings, never
        exit 2 "not found"), the uid collision check holds the new uid, and the mint refuses to
        hand it out again. The front door's own refresh is ONE incremental write: the dirty
        counter moves by exactly one (a full rebuild would reset it to 0)."""
        studio = self.door_studio("witness")
        writes_before = incremental_writes(studio)
        done = self.scaffold(studio, "--title", "widget")
        self.assertEqual(done.returncode, 0, "the front door refused:" + quoted(done.stderr))
        uid = done.stdout.strip().splitlines()[0].strip()
        first = studio.check_one(uid)
        self.assertNotIn("not found in source or vault index", first.stderr,
                         "check-one cannot see the fresh scaffold without a full rebuild:" + quoted(first.stderr))
        self.assertEqual(first.returncode, 1, "check-one on the fresh scaffold:" + quoted(first.stdout + first.stderr))
        legs = [line for line in first.stdout.splitlines() if "INCOMPLETE-LEG" in line]
        for leg, n in (("schema", 1), ("template", 2), ("verifier", 3)):
            self.assertTrue(any(f"leg {leg} ({n} of 3)" in line for line in legs),
                            f"check-one does not name the fresh scaffold's unfilled leg {leg}:" + quoted(first.stdout))
        self.assertEqual(len(legs), 3, "check-one names other than the three unfilled legs:" + quoted(first.stdout))
        minter = load_studio_minter(studio)
        self.assertIn(uid, minter.load_existing_uids(studio.root),
                      "the uid collision check does not see the fresh scaffold's uid")
        fresh = uid[:-1] + ("0" if uid[-1] != "0" else "1")
        # Whichever generator this mint width uses proposes the scaffold's uid first.
        with mock.patch.object(minter.gp, "composite_uid", side_effect=[uid, fresh]), \
                mock.patch.object(minter.secrets, "token_hex", side_effect=[uid, fresh]):
            minted = minter.mint(1, studio_root=studio.root)
        self.assertEqual(minted, [fresh], f"the mint handed out the fresh scaffold's uid {uid} again")
        self.assertEqual(incremental_writes(studio), writes_before + 1,
                         "the front door's index refresh was not exactly one incremental write")

    @as_assertion
    def test_rebuild_only_indexes_a_capsule_exactly_as_a_full_rebuild_does(self):
        """f015a39b7c1d What to Do 1: `tropo-rebuild-index.py --only <uid>` resolves a capsule
        under vault/capsules (whose name carries no uid) that the index has never held, and
        the rows it writes are byte-identical to the rows a full rebuild writes for it: the
        JSONL line on each surface and every SQLite row."""
        studio = self.door_studio("only")
        capsule = studio.add_capsule("gizmo", status="draft", mode="disabled", embedded=True,
                                     locked_by=None, locked_at=None)
        uid = _uid_for(capsule.name)
        self.assertNotIn(uid, index_uids(studio), "the fixture capsule is already indexed")
        only = rebuild_only(studio, uid)
        self.assertEqual(only.returncode, 0, "rebuild --only could not index a capsule under vault/capsules:"
                         + quoted(only.stdout + only.stderr))
        incremental = index_rows_for(studio, uid)
        self.assertEqual(len(incremental["00-index.jsonl"]) + len(incremental["00-archive-index.jsonl"]), 1,
                         f"rebuild --only did not write the capsule's one JSONL row: {incremental}")
        self.assertEqual(len(incremental["entries"]), 1, f"rebuild --only wrote no SQLite entry: {incremental}")
        built = studio.rebuild_index()
        self.assertEqual(built.returncode, 0, quoted(built.stdout) + quoted(built.stderr))
        full = index_rows_for(studio, uid)
        self.assertEqual(incremental, full, "rebuild --only wrote a capsule row that differs from the full rebuild's")

    @as_assertion
    def test_rebuild_only_refuses_two_capsules_declaring_one_uid_naming_both(self):
        """The capsule home's resolver never picks one of two capsules declaring the same uid:
        it refuses, naming both files, and writes nothing (as the friendly-path tool resolver
        refuses two tools declaring one uid)."""
        studio = self.door_studio("onlytwice")
        first = studio.add_capsule("gizmo", status="draft", mode="disabled", embedded=True,
                                   locked_by=None, locked_at=None)
        second = studio.write("vault/capsules/acme-gadget.capsule.md",
                              first.read_text(encoding="utf-8").replace("name: gizmo", "name: gadget"))
        uid = _uid_for(first.name)
        before = written_state(studio)
        only = rebuild_only(studio, uid)
        self.assertNotEqual(only.returncode, 0, "rebuild --only indexed one of two capsules declaring one uid")
        unnamed = [path.name for path in (first, second) if path.name not in only.stderr]
        self.assertEqual(unnamed, [], "rebuild --only refused two capsules declaring one uid without naming "
                         f"both: {unnamed} unnamed" + quoted(only.stderr))
        self.assertEqual(written_state(studio), before, "the refused --only wrote to the index")

    @as_assertion
    def test_rebuild_only_still_resolves_a_vault_files_uid_where_it_did(self):
        """The capsule home is probed only after every other home has missed, so a uid a
        vault/files record carries resolves to that record even when a capsule declares the
        same uid: reaching the capsule home changed how no existing uid resolves."""
        studio = self.door_studio("onlyfiles")
        capsule = studio.add_capsule("gizmo", status="draft", mode="disabled", embedded=True,
                                     locked_by=None, locked_at=None)
        uid = _uid_for(capsule.name)
        studio.write(f"vault/files/{uid}.md", f"---\nuid: '{uid}'\ntype: note\ntitle: a note\nstatus: active\n"
                                              f"created: '{CREATED}'\nmodified: '{CREATED}'\n---\n\n# a note\n")
        only = rebuild_only(studio, uid)
        self.assertEqual(only.returncode, 0, quoted(only.stdout + only.stderr))
        rows = index_rows_for(studio, uid)["00-index.jsonl"]
        self.assertEqual(len(rows), 1, f"--only wrote {len(rows)} current rows for {uid}")
        self.assertEqual(json.loads(rows[0]).get("path"), f"vault/files/{uid}.md",
                         "a uid a vault/files record carries now resolves to the capsule that shares it")

    @as_assertion
    def test_a_failed_index_refresh_leaves_no_capsule_and_the_registry_as_it_was(self):
        """f015a39b7c1d What to Do 2: when the front door's index refresh fails, the capsule and
        the registry are left as a failed regeneration leaves them: no capsule, and the
        registry's bytes and mode as they were. The refusal says the capsule could not be
        indexed and carries the refresh's own diagnostic; no index surface moved."""
        studio = self.door_studio("refreshfails")
        # The refresh needs the SQLite image; nothing the front door does before it reads it.
        (studio.root / "vault" / "00-index.sqlite").unlink()
        registry = studio.capsules / "mint-registry.json"
        registry.chmod(0o644)   # as a checkout leaves it; the front door's own write is 0600
        registry_before = (registry.read_bytes(), stat.S_IMODE(registry.stat().st_mode))
        capsules, before = self.capsule_files(studio), written_state(studio)
        done = self.scaffold(studio, "--title", "widget")
        self.assertNotEqual(done.returncode, 0, "the front door reported success though the capsule could not "
                            "be indexed:" + quoted(done.stdout + done.stderr))
        self.assertEqual(self.capsule_files(studio), capsules, "the capsule survived a failed index refresh")
        self.assertEqual((registry.read_bytes(), stat.S_IMODE(registry.stat().st_mode)), registry_before,
                         "the mint registry was not put back as it was after a failed index refresh")
        self.assertEqual(written_state(studio), before, "a failed index refresh left a write behind")
        self.assertIn("could not be indexed", done.stderr, "the refusal does not say the capsule could not be "
                      "indexed:" + quoted(done.stderr))
        self.assertIn("[rebuild --only]", done.stderr, "the refusal does not carry the refresh's own diagnostic:"
                      + quoted(done.stderr))

    @as_assertion
    def test_a_refresh_that_raises_leaves_no_capsule_and_the_registry_as_it_was(self):
        """The same outcome when the refresh raises instead of refusing: an error is put back
        and named in the same refusal; an interrupt is put back and passed on as it came.
        In-process, with the Studio's own front door; only the refresh is made to raise."""
        studio = self.door_studio("refreshraises")
        registry = studio.capsules / "mint-registry.json"
        registry.chmod(0o644)
        registry_before = (registry.read_bytes(), stat.S_IMODE(registry.stat().st_mode))
        capsules, before = self.capsule_files(studio), written_state(studio)
        minter = load_studio_minter(studio)
        freshener = minter._load_rebuild_index(studio.root)
        for raised in (OSError("the index disk went away"), KeyboardInterrupt()):
            with mock.patch.object(freshener, "freshen_one", side_effect=raised):
                with self.assertRaises(type(raised) if isinstance(raised, KeyboardInterrupt) else RuntimeError,
                                       msg=f"the front door did not refuse when the refresh raised {raised!r}") as caught:
                    minter.mint_file("capsule-definition", author=AUTHOR, title="widget", studio_root=studio.root)
            label = type(raised).__name__
            self.assertEqual(self.capsule_files(studio), capsules, f"the capsule survived a refresh that raised {label}")
            self.assertEqual((registry.read_bytes(), stat.S_IMODE(registry.stat().st_mode)), registry_before,
                             f"the mint registry was not put back as it was after a refresh that raised {label}")
            self.assertEqual(written_state(studio), before, f"a refresh that raised {label} left a write behind")
            if isinstance(raised, OSError):
                said = str(caught.exception)
                self.assertIn("could not be indexed", said, "the refusal does not say the capsule could not be "
                              "indexed: " + said)
                self.assertIn("OSError: the index disk went away", said, "the refusal does not name what the "
                              "refresh raised: " + said)

    @as_assertion
    def test_a_studio_without_the_index_tool_gets_no_capsule(self):
        """The front door loads the index's freshener before it writes anything: in a Studio
        whose tropo-rebuild-index.py is missing it refuses, naming the freshener, and leaves no
        capsule and the registry (bytes and mode) as it was."""
        studio = self.door_studio("nofreshener")
        (studio.tools / "tropo-rebuild-index.py").unlink()
        registry = studio.capsules / "mint-registry.json"
        registry.chmod(0o644)
        registry_before = (registry.read_bytes(), stat.S_IMODE(registry.stat().st_mode))
        capsules, before = self.capsule_files(studio), written_state(studio)
        done = self.scaffold(studio, "--title", "widget")
        self.assertNotEqual(done.returncode, 0, "the front door wrote a capsule it has no way to index:"
                            + quoted(done.stdout + done.stderr))
        self.assertEqual(self.capsule_files(studio), capsules,
                         "a capsule was left behind in a Studio without the index tool")
        self.assertEqual((registry.read_bytes(), stat.S_IMODE(registry.stat().st_mode)), registry_before,
                         "the mint registry moved in a Studio without the index tool")
        self.assertEqual(written_state(studio), before)
        self.assertIn("freshener", done.stderr, "the refusal does not name the missing freshener:"
                      + quoted(done.stderr))

    @as_assertion
    def test_a_failed_refresh_where_no_registry_was_leaves_none(self):
        """Put back means as it was: where there was no mint registry before the birth, a failed
        refresh leaves none (the front door's own write is taken away with the capsule). The
        CLI cannot reach this (the front door reads its template from the registry), so the
        front door's write is called in-process with a refresh that refuses."""
        studio = self.door_studio("noregistry")
        registry = studio.capsules / "mint-registry.json"
        registry.unlink()
        minter = load_studio_minter(studio)
        freshener = minter._load_rebuild_index(studio.root)
        out = studio.capsules / "acme-labs-widget.capsule.md"
        text = ("---\nuid: 'f0123456789a'\nname: widget\ntype: capsule-definition\nversion: '0.1'\n"
                "status: draft\nmint_mode: disabled\n---\n\n# widget\n")
        with mock.patch.object(freshener, "freshen_one", return_value=1):
            with self.assertRaises(RuntimeError, msg="the front door's write did not refuse a refused refresh"):
                minter._birth_capsule(studio.root, out, text)
        self.assertFalse(out.exists(), "the capsule survived a failed index refresh")
        self.assertFalse(registry.exists(), "a failed refresh left a mint registry where there was none")

    @as_assertion
    def test_a_warning_from_a_successful_refresh_reaches_the_user(self):
        """The refresh's own output is captured so the front door's stdout stays the bare uid;
        a warning it raises on a refresh that still succeeds is passed on, never swallowed."""
        studio = self.door_studio("refreshwarns")
        artifact = studio.root / ".tropo-studio" / "shards" / "index-rebuild-run.json"
        if artifact.exists():
            artifact.unlink()
        artifact.mkdir(parents=True)   # the run artifact cannot be written: the refresh warns, then succeeds
        done = self.scaffold(studio, "--title", "widget")
        self.assertEqual(done.returncode, 0, "the front door refused:" + quoted(done.stderr))
        self.assertEqual(len(done.stdout.strip().splitlines()), 1, "the front door's stdout is not the bare uid:"
                         + quoted(done.stdout))
        self.assertIn("run artifact update failed", done.stderr,
                      "the refresh's warning was swallowed:" + quoted(done.stderr))

    @as_assertion
    def test_the_basename_rule_names_every_other_human_type_exactly_as_before(self):
        """The differential over EVERY human type: the default rule (gp.mint_basename,
        `<slug>-<uid>.md` with the readable flag on, `<uid>.md` off) against the leg's
        rule, same inputs, byte-identical names; only capsule-definition differs."""
        registry = json.loads((ROOT / "vault" / "capsules" / "mint-registry.json").read_text(encoding="utf-8"))
        human = sorted(row["type"] for row in registry["types"] if row["mint_mode"] == "human")
        self.assertGreaterEqual(len(human), 12, human)
        flagged = Path(tempfile.mkdtemp(prefix="studio-types-flag-"))
        plain = Path(tempfile.mkdtemp(prefix="studio-types-noflag-"))
        self.addCleanup(shutil.rmtree, flagged, True)
        self.addCleanup(shutil.rmtree, plain, True)
        (flagged / gp.FLAG_PATH).parent.mkdir(parents=True)
        (flagged / gp.FLAG_PATH).write_text(json.dumps({"schema_version": 1, "enabled": True}), encoding="utf-8")
        self.assertTrue(gp.readable_minting_enabled(flagged))
        self.assertFalse(gp.readable_minting_enabled(plain))
        uid = "f0151234abcd"
        titles = (None, "A useful Studio roadmap", "Ünïcödé — the 2026 plan", "x" * 90, "   ", "widget")
        moved, declaring, compared = [], [], 0
        for type_name in human:
            leg = template_leg.load_mint_template(ROOT, type_name)
            if leg.basename is not None:
                declaring.append(type_name)
                continue
            for root in (flagged, plain):
                for title in titles:
                    compared += 1
                    old = gp.mint_basename(uid, title, root)
                    new = template_leg.output_basename(leg, uid=uid, title=title, studio_root=root)
                    if new != old:
                        moved.append(f"{type_name} {title!r}: {old} -> {new}")
        self.assertEqual(moved, [], "the basename rule renamed another type's records")
        self.assertEqual(declaring, ["capsule-definition"], "a type other than capsule-definition declares a basename")
        self.assertGreaterEqual(compared, 11 * 2 * len(titles))
        leg = template_leg.load_mint_template(ROOT, "capsule-definition")
        for root in (flagged, plain):
            self.assertEqual(template_leg.output_basename(leg, uid=uid, title="widget", studio_root=root,
                                                          prefix="acme"), "acme-widget.capsule.md")

    @as_assertion
    def test_the_capsule_checks_move_no_shipped_capsules_verdict(self):
        """check-one's two new capsule-definition findings (an unfilled leg, a filename
        discovery refuses) name no shipped capsule record, and do name each leg of the
        stamped scaffold."""
        discovery = template_leg.discover_capsules(ROOT)
        checked, named = 0, []
        for path in sorted((ROOT / "vault" / "capsules").glob("*.capsule.md")):
            text = path.read_text(encoding="utf-8")
            if template_leg._frontmatter_mapping(text, path).get("type") != "capsule-definition":
                continue
            checked += 1
            legs = template_leg.unfilled_capsule_legs(text)
            if legs:
                named.append(f"{path.name}: unfilled {legs}")
            entry = discovery.entry_named(path.name)
            if entry is not None and entry.error:
                named.append(f"{path.name}: {entry.error}")
        self.assertGreaterEqual(checked, 60, f"only {checked} shipped capsule records were read")
        self.assertEqual(named, [], "a new capsule-definition check reports a shipped capsule")
        scaffold = (ROOT / TEMPLATE_REL).read_text(encoding="utf-8")
        leg = template_leg.TemplateLeg(capsule_path=ROOT / CAPSULE_REL, capsule_type="capsule-definition",
                                       capsule_version="1.3", scaffold=scaffold,
                                       frontmatter_text=scaffold[4:scaffold.find("\n---", 4)],
                                       body_text=scaffold[scaffold.find("\n---", 4) + 4:])
        stamped = template_leg.stamp(leg, uid="f0123456789a", date="2026-10-06", author=AUTHOR,
                                     activation_uid=None, title="widget")
        self.assertEqual([(name, count) for name, count, _section in template_leg.unfilled_capsule_legs(stamped)],
                         [("schema", "1 of 3"), ("verifier", "3 of 3"), ("template", "2 of 3")])


# ===================================================== AC8 ======================
# Builder C. tropo-generate-mint-registry.py --eligibility: read-only, exits 0, two
# lists of the types the REGISTRY says are disabled. Eligible on evidence read from
# the capsule and the registry (status locked, or active for a tropo- capsule, by the
# registry's own gate; capsule_kind instance-type; a mint_template that exists with
# its declared sha256; instances verified by the generic leg or a check family in
# tropo-check-one's DISPATCHER); every other disabled type with its reasons, and
# evidence that cannot be resolved is 'unresolved: <what>', never an eligibility.

def bare_template_text(type_name: str) -> str:
    """A companion with the five mandatory tokens and NO REQUIRED placeholder: the
    generic leg has nothing to check on an instance stamped from it."""
    return template_text(type_name, "Notes").replace(
        "<!-- REQUIRED: the notes this record is about -->", "Written by the type's own tool.")


def bound_capsule(studio: "Studio", name: str, *, prefix: str = "acme", status: str = "locked",
                  kind: str | None = "instance-type", mode: str = "disabled", checks: bool = True,
                  drift: bool = False, template_present: bool = True, embedded: bool = False,
                  declare_sha: bool = True,
                  locked_by: str | None = PRINCIPAL, locked_at: str | None = "2026-10-02",
                  companion: str | None = None, enforced: bool = True, output_home: bool = True) -> Path:
    """A capsule that declares its whole mint binding whatever its mode: the state a
    capsule is in when it could be flipped to human (AC8). `checks=False` gives a
    companion with no REQUIRED placeholder; `drift=True` declares a sha256 the companion
    does not have; `declare_sha=False` declares none; `template_present=False` names a
    companion that is not there; `embedded=True` also carries a §Template leg (today's
    verifier for a disabled type). `companion` is the companion's own text (builder S2's
    witnesses); `enforced=False` declares no template_enforced_from; `output_home=False`
    declares no mint_output_home."""
    fname = f"{prefix}-{name}.capsule.md"
    template_rel = f"vault/capsules/templates/{prefix}-{name}.template.md"
    if companion is not None:
        text = companion
    else:
        text = template_text(name, "Customer") if checks else bare_template_text(name)
    if template_present:
        studio.write(template_rel, text)
    sha = hashlib.sha256(text.encode("utf-8") + (b"drifted" if drift else b"")).hexdigest()
    lines = ["---", f"uid: '{_uid_for(fname)}'", f"name: {name}", "type: capsule-definition"]
    if kind is not None:
        lines.append(f"capsule_kind: {kind}")
    lines += ["extends: core", "version: '1.0'", f"status: {status}"]
    if locked_by is not None:
        lines.append(f"locked_by: {locked_by}")
    if locked_at is not None:
        lines.append(f"locked_at: '{locked_at}'")
    if enforced:
        lines.append(f"template_enforced_from: '{ENFORCED_FROM}'")
    lines += [f"mint_mode: {mode}", f"mint_template: {template_rel}", "mint_template_version: '1.0'"]
    if declare_sha:
        lines.append(f"mint_template_sha256: {sha}")
    if output_home:
        lines.append("mint_output_home: vault/files")
    lines.append("---")
    body = f"\n# {name} capsule ({prefix})\n"
    if embedded:
        body += "\n## §Template\n\n~~~markdown\n" + template_text(name, "Customer") + "~~~\n"
    return studio.write(f"vault/capsules/{fname}", "\n".join(lines) + "\n" + body)


def _replaced_once(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"the fixture text {old!r} is not in the companion exactly once"
    return text.replace(old, new)


def witness_template_text(type_name: str, kind: str) -> str:
    """A companion that gives the generic leg exactly one kind of content check, or none
    (AC8's verifier witnesses; builder S2, Talos T110 round 2). Each carries the five
    mandatory tokens. 'enum': no REQUIRED marker at all, and one '# one of:' hint on status.
    'section': its one REQUIRED marker sits in an inline code span, which check-one never
    scans, under a fixed heading, which the leg makes a required section. 'placeholder':
    template_text's own REQUIRED placeholder, which an instance must fill. 'bare': the bare
    fixture's companion, with nothing for the generic leg to check."""
    if kind == "enum":
        return _replaced_once(bare_template_text(type_name), "status: active\n",
                              "status: active  # one of: active | closed\n")
    if kind == "section":
        return _replaced_once(template_text(type_name, "Customer"),
                              "<!-- REQUIRED: the customer this record is about -->",
                              "Name the customer; the placeholder grammar is `<!-- REQUIRED: the customer -->`.")
    if kind == "placeholder":
        return template_text(type_name, "Customer")
    if kind == "bare":
        return bare_template_text(type_name)
    raise ValueError(f"no witness companion of kind {kind!r}")


#: The content mutations of a minted witness instance (the stamped text in, the text out).
WITNESS_MUTATIONS = {
    "as stamped": lambda text: text,
    "status set outside its hint": lambda text: _replaced_once(text, "status: active", "status: bogus"),
    "every section deleted": lambda text: re.sub(r"(?ms)^## .*?(?=^## |\Z)", "", text),
    "placeholder filled, every section deleted": lambda text: re.sub(
        r"(?ms)^## .*?(?=^## |\Z)", "",
        _replaced_once(text, "<!-- REQUIRED: the customer this record is about -->", "Northwind.")),
}

#: AC8's verifier witnesses, one per kind of content check the generic leg applies, and the
#: two companions it has nothing to check against: (companion kind, whether the capsule
#: declares template_enforced_from, [(a content mutation of a minted instance, the finding
#: the REAL check-one gives it, or None when it passes)]).
GENERIC_WITNESSES = {
    # (i) enum: 0 REQUIRED markers; the hint is checked on every instance.
    "hinted": ("enum", True, [("as stamped", None), ("status set outside its hint", "INVALID-ENUM")]),
    # (ii) section: the marker is invisible to the instance check, the section is required.
    "quoted": ("section", True, [("as stamped", None), ("every section deleted", "MISSING-SECTION")]),
    # the placeholder alone: no template_enforced_from grandfathers the section, never the placeholder.
    "placeheld": ("placeholder", False, [("as stamped", "INCOMPLETE"),
                                         ("placeholder filled, every section deleted", None)]),
    # (iii) grandfather: quoted's companion, no template_enforced_from: nothing applies.
    "grandfathered": ("section", False, [("as stamped", None), ("every section deleted", None)]),
    # (iv) bare: nothing to check.
    "bare": ("bare", True, [("as stamped", None), ("every section deleted", None)]),
}


#: Each fixture type of the eligibility Studio, and the reason labels its evidence gives
#: (an empty set: eligible). `sound` and `capsule-definition` mint, so neither list names them.
ELIGIBILITY_EXPECTED = {
    "ready": set(),                          # Studio, locked with its lock recorded, disabled, a proven companion
    "compat": set(),                         # tropo-, active: Tropo's compatibility status holds
    "loop": set(),                           # a companion with nothing to check, but check-one's DISPATCHER runs loop's family
    "bare": {"no verifier"},                 # the same companion, and no family
    "hinted": set(),                         # 0 REQUIRED markers; an enum hint the generic leg checks
    "quoted": set(),                         # its one marker is in a code span (unseen); its section is required
    "placeheld": set(),                      # no template_enforced_from: the section is grandfathered, the placeholder is not
    "grandfathered": {"no verifier"},        # quoted's companion, no template_enforced_from: nothing applies
    "unbound": {"incomplete binding", "unresolved"},  # no mint_output_home: a flip would read no leg at all
    "drifted": {"drifted template"},         # the companion's sha256 is not the declared one
    "absent": {"missing template"},          # the named companion is not there
    "unhashed": {"unresolved"},              # the companion is there and the capsule declares no sha256: it cannot be matched
    "untemplated": {"missing template"},     # names no mint_template at all (an embedded leg is no binding)
    "activation": {"tool-written"},          # tropo-mint-id.py _SYSTEM_ONLY_TYPES: only tropo-activate.py writes it
    "structure": {"meta capsule"},
    "practice": {"convention capsule"},
    "unkinded": {"unresolved"},              # declares no capsule_kind: the default would be an inference
    "oddkind": {"unresolved"},               # a capsule_kind outside the enum
    "sketch": {"draft"},                     # a draft declaring human: the registry's row is disabled
    "relic": {"retired"},
    "unsigned": {"not locked"},              # a Studio capsule locked without locked_by and locked_at
    "handmade": {"not locked"},              # a Studio capsule at active: not the principal's lock
    "engine": {"draft", "tool-written"},     # a draft declaring system-only
    "broken": {"unresolved"},                # a locked Studio capsule whose companion drifted: no registry row
}
MINTING_FIXTURES = ("sound", "capsule-definition")


def eligibility_lists(output: str) -> tuple[dict, dict]:
    """({type: its evidence}, {type: [(label, reason), ...]}) from an --eligibility run."""
    eligible: dict = {}
    refused: dict = {}
    section = current = None
    for line in output.splitlines():
        if line.startswith("eligible ("):
            section, current = "eligible", None
            continue
        if line.startswith("not eligible ("):
            section, current = "refused", None
            continue
        if section is None:
            continue
        entry = re.match(r"^  (\S+) \((\S+)\)(?:: (.*))?$", line)
        if entry:
            current = entry.group(1)
            if section == "eligible":
                eligible[current] = entry.group(3) or ""
            else:
                refused[current] = []
            continue
        reason = re.match(r"^    - ([^:]+): (.*)$", line)
        if reason and section == "refused" and current is not None:
            refused[current].append((reason.group(1), reason.group(2)))
    return eligible, refused


class EligibilityIsReportedOnEvidence(unittest.TestCase):
    """AC8: mintability is derived and reported on named evidence, never guessed or
    flipped. Read-only, exits 0; it writes nothing."""

    def eligibility_studio(self, label: str, **kwargs) -> Studio:
        studio = Studio(label, **kwargs)
        self.addCleanup(studio.close)
        bound_capsule(studio, "ready")
        bound_capsule(studio, "compat", prefix="tropo", status="active", locked_by=None, locked_at=None)
        bound_capsule(studio, "loop", prefix="tropo", checks=False, locked_by=None, locked_at=None)
        bound_capsule(studio, "bare", checks=False)
        for name, (kind, enforced, _cases) in GENERIC_WITNESSES.items():
            if name != "bare":
                bound_capsule(studio, name, companion=witness_template_text(name, kind), enforced=enforced)
        bound_capsule(studio, "unbound", output_home=False)
        bound_capsule(studio, "drifted", drift=True, embedded=True)
        bound_capsule(studio, "absent", template_present=False, embedded=True)
        bound_capsule(studio, "unhashed", declare_sha=False, embedded=True)
        studio.add_capsule("untemplated", mode="disabled", embedded=True, extra="capsule_kind: instance-type")
        bound_capsule(studio, "activation", prefix="tropo", locked_by=None, locked_at=None)
        bound_capsule(studio, "structure", kind="meta")
        bound_capsule(studio, "practice", kind="convention")
        bound_capsule(studio, "unkinded", kind=None)
        bound_capsule(studio, "oddkind", kind="widget-type")
        bound_capsule(studio, "sketch", status="draft", mode="human")
        bound_capsule(studio, "relic", status="retired", mode="human")
        bound_capsule(studio, "unsigned", mode="human", locked_by=None, locked_at=None)
        bound_capsule(studio, "handmade", status="active", mode="human")
        bound_capsule(studio, "engine", status="draft", mode="system-only")
        bound_capsule(studio, "sound", mode="human")
        bound_capsule(studio, "broken", mode="human", drift=True)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "the generator refused the eligibility fixture:" + quoted(done.stderr))
        return studio

    def report(self, studio: Studio):
        done = studio.generate("--eligibility")
        self.assertEqual(done.returncode, 0, "--eligibility did not exit 0:" + quoted(done.stdout + done.stderr))
        eligible, refused = eligibility_lists(done.stdout)
        self.assertTrue(eligible or refused, "--eligibility printed neither list:" + quoted(done.stdout + done.stderr))
        return done, eligible, refused

    @as_assertion
    def test_each_disabled_type_is_listed_once_with_its_evidence_or_its_reasons(self):
        _done, eligible, refused = self.report(self.eligibility_studio("table"))
        wrong = []
        for name, expected in ELIGIBILITY_EXPECTED.items():
            labels = {label for label, _reason in refused.get(name, [])}
            if name in eligible and name in refused:
                wrong.append(f"{name} is in both lists")
            elif not expected and name not in eligible:
                wrong.append(f"{name} has its evidence and is not listed eligible: {refused.get(name)}")
            elif expected and name in eligible:
                wrong.append(f"{name} is wrongly listed as eligible (its evidence gives {sorted(expected)})")
            elif expected and name not in refused:
                wrong.append(f"{name} is in neither list")
            elif expected and labels != expected:
                wrong.append(f"{name}: reasons {sorted(labels)}, where its evidence gives {sorted(expected)}: "
                             f"{refused[name]}")
        for name in MINTING_FIXTURES:
            if name in eligible or name in refused:
                wrong.append(f"{name} mints, and is judged as a disabled type")
        self.assertEqual(wrong, [], "the eligibility report does not follow the evidence:\n" + "\n".join(wrong))

    @as_assertion
    def test_a_drifted_or_missing_template_is_never_eligible(self):
        _done, eligible, refused = self.report(self.eligibility_studio("template"))
        self.assertNotIn("drifted", eligible, "drifted is wrongly listed as eligible: its companion's sha256 drifted")
        drift = dict(refused.get("drifted", []))
        self.assertIn("drifted template", drift, refused.get("drifted"))
        self.assertIn("acme-drifted.template.md", drift["drifted template"])
        self.assertIn("actual", drift["drifted template"], "the drift reason does not give both hashes")
        for name, path in (("absent", "acme-absent.template.md"), ("untemplated", "mint_template")):
            self.assertNotIn(name, eligible, f"{name} is wrongly listed as eligible: it has no companion")
            reasons = dict(refused.get(name, []))
            self.assertIn(path, reasons.get("missing template", ""), refused.get(name))
        self.assertIn("ready", eligible, refused.get("ready"))
        for evidence in ("status locked", "capsule_kind instance-type", "acme-ready.template.md", "sha256",
                         "generic leg"):
            self.assertIn(evidence, eligible["ready"], "the eligible line does not name its evidence")
        self.assertIn("loop_validators.run_all_loop_checks", eligible.get("loop", ""),
                      "loop is not named as verified by its DISPATCHER check family")
        self.assertIn("status active", eligible.get("compat", ""))

    @as_assertion
    def test_unresolvable_evidence_is_unresolved_never_eligible(self):
        _done, eligible, refused = self.report(self.eligibility_studio("unresolved"))
        for name, what in (("unkinded", "capsule_kind is not declared"), ("oddkind", "widget-type"),
                           ("broken", "no registry row")):
            self.assertNotIn(name, eligible, f"{name} is wrongly listed as eligible: its evidence is unresolved")
            unresolved = [reason for label, reason in refused.get(name, []) if label == "unresolved"]
            self.assertTrue(unresolved and any(what in reason for reason in unresolved),
                            f"{name} is not 'unresolved: {what}': {refused.get(name)}")
        broken = " ".join(reason for _label, reason in refused["broken"])
        self.assertIn("acme-broken.capsule.md", broken)
        self.assertIn("companion hash drift", broken)

    @as_assertion
    def test_a_tool_written_type_is_never_eligible(self):
        _done, eligible, refused = self.report(self.eligibility_studio("toolwritten"))
        self.assertNotIn("activation", eligible,
                         "activation is wrongly listed as eligible: tropo-mint-id.py _SYSTEM_ONLY_TYPES names it")
        written = [reason for label, reason in refused.get("activation", []) if label == "tool-written"]
        self.assertTrue(written, f"activation is not listed as tool-written: {refused.get('activation')}")
        self.assertIn("_SYSTEM_ONLY_TYPES", written[0])
        self.assertIn("tropo-activate.py", written[0], "the reason does not name the tool that writes it")
        engine = [reason for label, reason in refused.get("engine", []) if label == "tool-written"]
        self.assertTrue(engine and "system-only" in engine[0], refused.get("engine"))

    @as_assertion
    def test_the_judged_types_are_the_registrys_disabled_rows(self):
        """The report reads the REGISTRY's mode, not the mode a capsule declares: a capsule
        declaring human whose row the gate disabled is judged, on its evidence, never
        passed over as minting and never eligible because it declares human."""
        studio = self.eligibility_studio("partition")
        _done, eligible, refused = self.report(studio)
        rows = registry_rows(studio.registry())
        disabled = {name for name, row in rows.items() if row["mint_mode"] == "disabled"}
        judged = (set(eligible) | set(refused)) - {"broken"}
        self.assertEqual(set(eligible) & set(refused), set(), "a type is in both lists")
        unjudged = sorted(disabled - judged)
        self.assertEqual(unjudged, [], f"the report reads the capsule's declared mint_mode, not the registry: "
                                       f"{unjudged} (disabled in the registry) are in neither list")
        self.assertEqual(sorted(judged - disabled), [], "a type the registry says mints is judged")
        for name in ("sketch", "relic", "unsigned", "handmade", "engine"):
            self.assertNotIn(name, eligible, f"{name} is wrongly listed as eligible: it declares a mode the "
                                             "registry's gate disabled")
            self.assertIn(name, refused, f"the report reads the capsule's declared mint_mode, not the registry: "
                                         f"{name} is in neither list")
        self.assertIn("ready", eligible, "the report reads the capsule's declared mint_mode, not its evidence: "
                                         f"ready declares disabled and has every piece of evidence: {refused.get('ready')}")

    @as_assertion
    def test_it_writes_nothing_and_judges_nothing_on_a_stale_registry(self):
        studio = self.eligibility_studio("readonly")
        before = tree_bytes(studio.root)
        done, _eligible, _refused = self.report(studio)
        self.assertEqual(tree_bytes(studio.root), before, "--eligibility wrote into the Studio")
        self.assertIn("read-only", done.stdout)
        capsule = studio.capsules / "acme-ready.capsule.md"
        capsule.write_text(capsule.read_text(encoding="utf-8") + "\nAn edit the registry has not seen.\n",
                           encoding="utf-8")
        before = tree_bytes(studio.root)
        stale = studio.generate("--eligibility")
        self.assertEqual(stale.returncode, 0, quoted(stale.stdout + stale.stderr))
        self.assertEqual(tree_bytes(studio.root), before, "--eligibility on a stale registry wrote into the Studio")
        eligible, _refused = eligibility_lists(stale.stdout)
        self.assertEqual(eligible, {}, "a type is judged eligible from a stale registry")
        self.assertIn("unresolved", stale.stdout)
        self.assertIn("stale", stale.stdout)

    @as_assertion
    def test_a_tool_list_that_cannot_be_read_leaves_its_types_unresolved(self):
        studio = self.eligibility_studio("unreadable", with_tools=True)
        check_one = studio.tools / "tropo-check-one.py"
        text = check_one.read_text(encoding="utf-8")
        self.assertEqual(text.count("\nDISPATCHER:"), 1)
        check_one.write_text(text.replace("\nDISPATCHER:", "\nDISPATCHER_MOVED:"), encoding="utf-8")
        _done, eligible, refused = self.report(studio)
        self.assertNotIn("loop", eligible, "loop is wrongly listed as eligible: its check family cannot be read")
        self.assertTrue(any(label == "unresolved" and "DISPATCHER" in reason for label, reason in refused.get("loop", [])),
                        f"loop is not 'unresolved' when DISPATCHER cannot be read: {refused.get('loop')}")
        self.assertIn("ready", eligible, "a type the generic leg verifies needs no DISPATCHER")
        minter = studio.tools / "tropo-mint-id.py"
        text = minter.read_text(encoding="utf-8")
        self.assertEqual(text.count("\n_SYSTEM_ONLY_TYPES = "), 1)
        minter.write_text(text.replace("\n_SYSTEM_ONLY_TYPES = ", "\n_SYSTEM_ONLY_MOVED = "), encoding="utf-8")
        _done, eligible, refused = self.report(studio)
        self.assertEqual(eligible, {}, "a type is listed eligible while the tool-written list cannot be read")
        for name in ELIGIBILITY_EXPECTED:
            if name != "broken":
                self.assertTrue(any(label == "unresolved" and "_SYSTEM_ONLY_TYPES" in reason
                                    for label, reason in refused.get(name, [])), f"{name}: {refused.get(name)}")

    @as_assertion
    def test_on_the_real_tree_it_names_the_eligible_types_and_moves_no_byte(self):
        capsules = ROOT / "vault" / "capsules"

        def capsule_bytes():
            return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(capsules.rglob("*")) if p.is_file()}

        before = capsule_bytes()
        done = run_tool(TOOLS, "tropo-generate-mint-registry.py", "--vault-path", str(ROOT), "--eligibility")
        self.assertEqual(done.returncode, 0, quoted(done.stdout + done.stderr))
        self.assertEqual(capsule_bytes(), before, "--eligibility on the real tree changed vault/capsules")
        eligible, refused = eligibility_lists(done.stdout)
        rows = registry_rows(json.loads((capsules / "mint-registry.json").read_text(encoding="utf-8")))
        disabled = {name for name, row in rows.items() if row["mint_mode"] == "disabled"}
        self.assertEqual(set(eligible) | set(refused), disabled,
                         "the real tree's report does not judge exactly the registry's disabled types")
        self.assertEqual(set(eligible) & set(refused), set())
        self.assertRegex(done.stdout, rf"(?m)^eligible \({len(eligible)}\)")
        self.assertRegex(done.stdout, rf"(?m)^not eligible \({len(refused)}\)")
        self.assertTrue(all(reasons for reasons in refused.values()), "a type is not eligible with no reason")

    @as_assertion
    def test_the_generic_leg_verifies_on_each_content_check_it_applies(self):
        """Builder S2 (Talos T110 round 2; Metis review 342 item 2, Argus A211 ruling 2):
        'verified by the generic leg' means the leg can reject an instance stamped from the
        companion on its content: a REQUIRED placeholder find_required_placeholders sees, a
        required section the leg does not grandfather away, or an enum hint. One witness per
        kind; a companion with none of the three has no verifier, and the evidence says why.
        The stamp checks every leg applies (identity, capsule_version, a stray token) are not
        counted: they would make every companion verified."""
        _done, eligible, refused = self.report(self.eligibility_studio("witnesses"))

        def labels(name):
            return {label for label, _reason in refused.get(name, [])}

        def reasons(name):
            return " ".join(reason for _label, reason in refused.get(name, []))

        wrong = []
        # (i) enum: no REQUIRED marker at all.
        if "hinted" not in eligible:
            wrong.append("hinted is not verified by its enum hint (status, one of active | closed); it carries no "
                         f"REQUIRED marker: {refused.get('hinted')}")
        elif "enum hint" not in eligible["hinted"] or "status" not in eligible["hinted"]:
            wrong.append(f"hinted's evidence does not name its enum hint on status: {eligible['hinted']}")
        # (ii) section: its one marker is in a code span, so no placeholder is seen.
        if "quoted" not in eligible:
            wrong.append(f"quoted is not verified by its required section 'Customer': {refused.get('quoted')}")
        else:
            if "required section" not in eligible["quoted"] or "'Customer'" not in eligible["quoted"]:
                wrong.append(f"quoted's evidence does not name its required section 'Customer': {eligible['quoted']}")
            if "REQUIRED placeholder" in eligible["quoted"]:
                wrong.append("quoted's evidence names a REQUIRED placeholder check-one never sees (its one marker "
                             f"is in a code span): {eligible['quoted']}")
        # The placeholder alone: the capsule grandfathers the section, never the placeholder.
        if "placeheld" not in eligible:
            wrong.append("placeheld is not verified by the REQUIRED placeholder its instances carry (check-one "
                         f"reports it surviving, grandfathered or not): {refused.get('placeheld')}")
        else:
            if "REQUIRED placeholder" not in eligible["placeheld"]:
                wrong.append(f"placeheld's evidence does not name its REQUIRED placeholder: {eligible['placeheld']}")
            if "required section" in eligible["placeheld"]:
                wrong.append("placeheld's evidence names a required section its capsule grandfathers (no "
                             f"template_enforced_from): {eligible['placeheld']}")
        # (iii) grandfather: a required section, every instance grandfathered, the marker unseen.
        if "grandfathered" in eligible:
            wrong.append("grandfathered is wrongly listed as verified: its capsule declares no "
                         "template_enforced_from, so the section check grandfathers every instance, and its one "
                         f"REQUIRED marker is in a code span: {eligible['grandfathered']}")
        elif labels("grandfathered") != {"no verifier"} or not all(
                word in reasons("grandfathered") for word in ("'Customer'", "grandfather", "code span")):
            wrong.append("grandfathered's reason does not say its section 'Customer' is grandfathered and its "
                         f"marker sits in a code span: {refused.get('grandfathered')}")
        # (iv) bare: nothing to check, and the reason says so for each kind.
        if "bare" in eligible:
            wrong.append(f"bare is wrongly listed as verified: its companion gives nothing to check: {eligible['bare']}")
        elif labels("bare") != {"no verifier"} or not all(
                words in reasons("bare") for words in ("no REQUIRED placeholder", "no required section",
                                                       "no enum hint")):
            wrong.append(f"bare's reason does not name each kind of check it lacks: {refused.get('bare')}")
        # A binding a flip would refuse gives no leg to judge: unresolved, never guessed.
        if not any(label == "unresolved" and "mint_output_home" in reason
                   for label, reason in refused.get("unbound", [])):
            wrong.append("unbound's verifier is not unresolved, though a flip to human would read no leg (its "
                         f"binding declares no mint_output_home): {refused.get('unbound')}")
        self.assertEqual(wrong, [], "the generic leg's verifier evidence is not its content checks:\n" + "\n".join(wrong))

    @as_assertion
    def test_each_witness_verdict_is_what_the_real_check_one_does_once_it_mints(self):
        """Each witness is judged disabled, then flipped to human in the same Studio, minted
        through the REAL door and checked by the REAL check-one's generic tier: the
        verdict before the flip must be what the tier does after it. Verified exactly when
        the tier rejects one of the witness's content mutations."""
        studio = Studio("witness-live", with_tools=True)
        self.addCleanup(studio.close)
        for name, (kind, enforced, _cases) in GENERIC_WITNESSES.items():
            bound_capsule(studio, name, companion=witness_template_text(name, kind), enforced=enforced)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "the generator refused the witnesses:" + quoted(done.stderr))
        _done, eligible, refused = self.report(studio)
        # The flip AC8 judges, made here: each capsule to human, the registry regenerated.
        for name in GENERIC_WITNESSES:
            capsule = studio.capsules / f"acme-{name}.capsule.md"
            capsule.write_text(replace_line(capsule.read_text(encoding="utf-8"), r"^mint_mode: disabled$",
                                            "mint_mode: human"), encoding="utf-8")
        make_ready(self, studio)
        facts, rejected = [], {}
        for name, (_kind, _enforced, cases) in GENERIC_WITNESSES.items():
            minted = studio.mint("--type", name, "--author", AUTHOR)
            self.assertEqual(minted.returncode, 0, f"the flipped witness {name} did not mint:" + quoted(minted.stderr))
            uid = minted_uid(minted)
            record = studio.root / "vault" / "files" / f"{uid}.md"
            stamped = record.read_text(encoding="utf-8")
            rejected[name] = []
            for label, finding in cases:
                record.write_text(WITNESS_MUTATIONS[label](stamped), encoding="utf-8")
                checked = studio.check_one(uid)
                said = quoted(checked.stdout + checked.stderr)
                if finding is None and (checked.returncode != 0 or "SKIP" in checked.stdout):
                    facts.append(f"{name}, {label}: the real check-one did not pass it (exit {checked.returncode}):{said}")
                elif finding is not None and (checked.returncode != 1 or finding not in checked.stdout):
                    facts.append(f"{name}, {label}: the real check-one did not report {finding} "
                                 f"(exit {checked.returncode}):{said}")
                elif finding is not None:
                    rejected[name].append(f"{label}: {finding}")
            record.write_text(stamped, encoding="utf-8")
        self.assertEqual(facts, [], "the real generic tier does not do what the witness table says:\n"
                         + "\n".join(facts))
        disagree = [
            f"{name}: the eligibility report says {'verified' if name in eligible else 'no verifier'} before the "
            f"flip ({eligible.get(name) or refused.get(name)}), but once flipped and minted the real check-one "
            + ("rejects " + "; ".join(rejected[name]) if rejected[name] else "passes every content mutation tried")
            for name in GENERIC_WITNESSES if (name in eligible) != bool(rejected[name])]
        self.assertEqual(disagree, [], "the eligibility verdict is not what the real generic tier does:\n"
                         + "\n".join(disagree))


# ===================================================== AC9 ======================
# Builder C. The sequence the capsule of capsules advertises, through the REAL entry
# points: scaffold (the front door, which regenerates the registry and prints the next
# commands), fill the three legs, regenerate, plant-test with --output-dir, the
# principal locks, regenerate, mint a real record that passes check-one. A bad capsule
# stays local to itself and recovers: a malformed Studio capsule is reported by file and
# reason; a same-origin collision stops the run naming both files; a locked Studio
# capsule's row-level problem (the correction) is skipped and named, never fatal.

LOCKED_AT = "2026-10-06"

#: The row-level problems the registry raises for a capsule it validates, as (type name,
#: how it is planted, the reason the generator names). For a Studio capsule each is now
#: local to it; for a tropo- capsule each still stops the run.
ROW_PROBLEMS = (
    ("absent", "its companion template is not there", "mint_template is missing at"),
    ("drifted", "its companion's sha256 drifted", "companion hash drift"),
    ("badmode", "an invalid mint_mode", "invalid mint_mode"),
    ("unversioned", "no version", "no version for registry binding"),
    ("boolean", "the retired boolean mintable", "retired boolean mintable"),
    ("unbound", "a missing binding field", "missing binding field"),
    ("tokens", "a token set that is wrong", "invalid mint token set"),
    ("homeless", "a missing mint_output_home", "mint_output_home is missing at"),
    # T110, from my own mutants and a field-by-value fuzz of one capsule (six row fields, nine
    # shapes): the first two are the exceptions the correction catches by class and no fixture
    # reached (a bare OSError out of read_bytes; a bare UnicodeEncodeError out of the path
    # check); the last three stopped the run for every type, a bare ValueError twice and a
    # bare TypeError once.
    ("unreadable", "its companion cannot be read", "Permission denied"),
    ("surrogate", "a mint_template the file system cannot encode", "surrogates not allowed"),
    ("nulbyte", "a mint_template with an embedded null byte", "embedded null byte"),
    ("nulhome", "a mint_output_home with an embedded null byte", "embedded null byte"),
    ("listmode", "a mint_mode that is a list", "invalid mint_mode"),
)


def replace_line(text: str, pattern: str, replacement: str) -> str:
    new, count = re.subn(pattern, lambda _m: replacement, text, count=1, flags=re.MULTILINE)
    assert count == 1, f"the fixture line {pattern!r} is not in the capsule"
    return new


def plant_row_problem(studio: "Studio", name: str, prefix: str = "acme") -> Path:
    """A locked capsule declaring human (a Studio one with its lock recorded), then broken
    one way: the way ROW_PROBLEMS names for `name`."""
    tropo = prefix == "tropo"
    capsule = studio.add_capsule(name, prefix=prefix, locked_by=None if tropo else PRINCIPAL,
                                 locked_at=None if tropo else "2026-10-02")
    template = studio.capsules / "templates" / f"{prefix}-{name}.template.md"
    text = capsule.read_text(encoding="utf-8")
    if name == "absent":
        template.unlink()
    elif name == "drifted":
        template.write_bytes(template.read_bytes() + b"\nan edit the declared sha256 does not know\n")
    elif name == "badmode":
        text = replace_line(text, r"^mint_mode: human$", "mint_mode: humane")
    elif name == "unversioned":
        text = replace_line(text, r"^version: '1\.0'\n", "")
    elif name == "boolean":
        text = replace_line(text, r"^mint_mode: human$", "mint_mode: human\nmintable: true")
    elif name == "unbound":
        text = replace_line(text, r"^mint_template_version: '1\.0'\n", "")
    elif name == "tokens":
        old = hashlib.sha256(template.read_bytes()).hexdigest()
        template.write_text(template.read_text(encoding="utf-8") + "\ncolour: <<MINT:colour>>\n", encoding="utf-8")
        text = text.replace(old, hashlib.sha256(template.read_bytes()).hexdigest())
    elif name == "homeless":
        text = replace_line(text, r"^mint_output_home: vault/files$", "mint_output_home: vault/nowhere")
    elif name == "unreadable":
        template.chmod(0)
        if os.access(template, os.R_OK):
            raise unittest.SkipTest("this user reads a mode 0 file, so an unreadable companion cannot be planted")
    elif name == "surrogate":
        text = replace_line(text, r"^mint_template: .*$", 'mint_template: "\\ud800"')
    elif name == "nulbyte":
        text = replace_line(text, r"^mint_template: .*$", 'mint_template: "a\\0b"')
    elif name == "nulhome":
        text = replace_line(text, r"^mint_output_home: vault/files$", 'mint_output_home: "vault/\\0"')
    elif name == "listmode":
        text = replace_line(text, r"^mint_mode: human$", "mint_mode: [human]")
    else:
        raise AssertionError(f"no row problem named {name!r}")
    capsule.write_text(text, encoding="utf-8")
    return capsule


def minted_uid(done) -> str:
    return done.stdout.strip().splitlines()[0].strip()


class ScaffoldFillPlantLockMint(unittest.TestCase):
    """AC9: the sequence the capsule advertises works end to end, and a bad capsule
    recovers. The registry is regenerated at each point the capsule's bytes change (the
    mint refuses a stale registry for every type until it is), with the command the
    front door printed."""

    def sequence_studio(self, label: str) -> Studio:
        """A Studio with its own tools and one locked Studio type, gadget, that mints: the
        witness that every other type keeps minting (and refuses a stale registry)."""
        studio = tool_studio(self, label)
        studio.add_capsule("gadget")
        make_ready(self, studio)
        named = studio.mint("--set-entity-name", "Acme Labs")
        self.assertEqual(named.returncode, 0, quoted(named.stderr))
        return studio

    def run_printed(self, studio: Studio, command: str):
        """A command exactly as the front door printed it, run from the Studio root."""
        argv = shlex.split(command)
        self.assertEqual(argv[0], "python3", f"the printed command is not a python3 command: {command!r}")
        return subprocess.run([sys.executable, "-B", *argv[1:]], cwd=str(studio.root), env=clean_env(),
                              capture_output=True, text=True, timeout=900)

    def regenerate(self, studio: Studio, when: str) -> None:
        done = self.run_printed(studio, self.regeneration)
        self.assertEqual(done.returncode, 0, f"the printed regeneration {when} refused:" + quoted(done.stderr))
        self.assertEqual(studio.generate("--check").returncode, 0, f"the registry is still stale {when}")

    def indexed_status(self, studio: Studio, uid: str) -> str:
        """The `status` the index's current row holds for `uid` (exactly one row, or the test fails)."""
        rows = index_rows_for(studio, uid)["00-index.jsonl"]
        self.assertEqual(len(rows), 1, f"the index holds {len(rows)} current rows for {uid}")
        return json.loads(rows[0]).get("status")

    def assert_stale_for_every_type(self, studio: Studio, when: str) -> None:
        """The mint refuses a stale registry for EVERY type until it is regenerated."""
        for args in (("--type", "gadget", "--author", AUTHOR), ("--list-types",)):
            done = studio.mint(*args)
            self.assertNotEqual(done.returncode, 0, f"{' '.join(args)} ran on a stale registry {when}:"
                                + quoted(done.stdout))
            self.assertIn("stale", done.stderr, f"{' '.join(args)} refused {when}, but not as stale:"
                          + quoted(done.stderr))

    @as_assertion
    def test_the_advertised_sequence_scaffolds_fills_plants_locks_and_mints(self):
        studio = self.sequence_studio("sequence")
        # 1. Scaffold: the front door writes the draft, regenerates the registry, prints the next commands.
        door = studio.mint("--type", "capsule-definition", "--title", "widget", "--author", AUTHOR)
        self.assertEqual(door.returncode, 0, "the front door refused:" + quoted(door.stderr))
        capsule_uid = minted_uid(door)
        rel = "vault/capsules/acme-labs-widget.capsule.md"
        capsule = studio.root / rel
        self.assertTrue(capsule.is_file(), f"the front door did not write {rel}:" + quoted(door.stderr))
        printed = door.stderr
        regeneration = re.search(r"python3 vault/tools/tropo-generate-mint-registry\.py", printed)
        plant = re.search(r"python3 vault/tools/tropo-mint-id\.py --type widget --author \S+ --output-dir "
                          r"agents/<slug>/\.tropo-capsule/workspace/<dir>", printed)
        index_refresh = re.search(rf"python3 vault/tools/tropo-rebuild-index\.py --only {capsule_uid}(?![0-9a-f])", printed)
        steps = {"the regeneration": regeneration, "the plant test": plant,
                 "the principal's lock": "locked_by" in printed and "locked_at" in printed,
                 "the index refresh after the lock": index_refresh,
                 "check-one": "tropo-check-one.py" in printed}
        missing = [step for step, found in steps.items() if not found]
        self.assertFalse(missing, "the front door does not print the sequence's commands: " + "; ".join(missing)
                         + quoted(printed))
        self.regeneration = regeneration.group(0)
        self.index_refresh = index_refresh.group(0)
        self.assertEqual(studio.generate("--check").returncode, 0, "the front door left the registry stale")
        # 2. Fill the three legs (and every other REQUIRED section), declaring the binding a plant test needs.
        template_rel = "vault/capsules/templates/acme-labs-widget.template.md"
        companion = studio.write(template_rel, template_text("widget", "Customer"))
        # Only the four binding fields the front door names: no enforcement start is added by hand.
        # The scaffold's own template_enforced_from_version must make the record's sections checked
        # (AC6 on the advertised path; until argus-a212's gate this line added template_enforced_from
        # itself, and a front-door type's records were never section-checked in a real Studio).
        binding = (f"mint_mode: human\nmint_template: {template_rel}\nmint_template_version: '1.0'\n"
                   f"mint_template_sha256: {hashlib.sha256(companion.read_bytes()).hexdigest()}\n"
                   f"mint_output_home: vault/files")
        filled = re.sub(r"<!--\s*REQUIRED[^\n]*?-->", "Written in full.", capsule.read_text(encoding="utf-8"))
        capsule.write_text(replace_line(filled, r"^mint_mode: disabled\b[^\n]*$", binding), encoding="utf-8")
        self.assert_stale_for_every_type(studio, "after the legs were filled")
        # 3. Regenerate, with the command the front door printed. The draft stays disabled.
        self.regenerate(studio, "after the legs were filled")
        row = registry_rows(studio.registry())["widget"]
        self.assertEqual((row["mint_mode"], row.get("mint_blocked")), ("disabled", "capsule status draft"), row)
        # 4. The plant test: one instance into scratch, nothing real.
        before = written_state(studio)
        planted = studio.mint("--type", "widget", "--author", AUTHOR, "--output-dir", WORKSPACE)
        self.assertEqual(planted.returncode, 0, "the plant test of the filled draft refused:" + quoted(planted.stderr))
        self.assertTrue((studio.root / WORKSPACE / f"{minted_uid(planted)}.md").is_file(), quoted(planted.stderr))
        self.assertEqual(written_state(studio), before, "the plant test wrote something real")
        refused = studio.mint("--type", "widget", "--author", AUTHOR)
        self.assertNotEqual(refused.returncode, 0, "the draft widget minted a real record before the lock")
        # 5. The Studio's principal locks it (status locked, with locked_by and locked_at).
        capsule.write_text(replace_line(capsule.read_text(encoding="utf-8"), r"^status: draft\b[^\n]*$",
                                        f"status: locked\nlocked_by: {PRINCIPAL}\nlocked_at: '{LOCKED_AT}'"),
                           encoding="utf-8")
        self.assert_stale_for_every_type(studio, "after the lock")
        # 5b. The lock is a hand edit: the capsule's index row still says draft until the printed
        # single-record refresh runs (A211's ruling on F1). The step is needed, and it works.
        self.assertEqual(self.indexed_status(studio, capsule_uid), "draft",
                         "the capsule's index row followed a hand edit with no refresh: the printed step is vacuous")
        refreshed = self.run_printed(studio, self.index_refresh)
        self.assertEqual(refreshed.returncode, 0, "the printed index refresh after the lock refused:"
                         + quoted(refreshed.stdout + refreshed.stderr))
        self.assertEqual(self.indexed_status(studio, capsule_uid), "locked",
                         "the printed index refresh did not bring the capsule's index row to the lock")
        # 6. Regenerate (the step the skip-regeneration control removes).
        self.regenerate(studio, "after the lock")
        # 7. Mint a real record, and it passes check-one, verified by the Studio's own template.
        minted = studio.mint("--type", "widget", "--author", AUTHOR)
        self.assertEqual(minted.returncode, 0, "the final mint of the locked widget refused:" + quoted(minted.stderr))
        uid = minted_uid(minted)
        records = sorted((studio.root / "vault" / "files").glob(f"*{uid}.md"))
        self.assertEqual(len(records), 1, f"no record of {uid} in vault/files:" + quoted(minted.stderr))
        self.assertIn("type: widget", records[0].read_text(encoding="utf-8"))
        unfilled = studio.check_one(uid)
        self.assertEqual(unfilled.returncode, 1, "check-one passed a record whose placeholder survives:"
                         + quoted(unfilled.stdout + unfilled.stderr))
        self.assertIn("INCOMPLETE", unfilled.stdout)
        records[0].write_text(records[0].read_text(encoding="utf-8").replace(
            "<!-- REQUIRED: the customer this record is about -->", "Northwind, the pilot customer."), encoding="utf-8")
        checked = studio.check_one(uid)
        self.assertEqual(checked.returncode, 0, "the minted widget record does not pass check-one:"
                         + quoted(checked.stdout + checked.stderr))
        self.assertNotIn("SKIP", checked.stdout)
        # 7b. AC6 on the advertised path: delete the template's required section from the finished
        # record and check-one reports it (the scaffold's version floor, not a hand-added date).
        finished = records[0].read_text(encoding="utf-8")
        records[0].write_text(re.sub(r"\n## Customer\n.*\Z", "\n", finished, flags=re.S), encoding="utf-8")
        # Both real readers are asked before either is judged, so a failure names each verdict (AC6: BOTH).
        missing = studio.check_one(uid)
        report = section_lines(studio.validate(), "Live Template + Body Shape")
        caught = (missing.returncode == 1 and "MISSING-SECTION" in missing.stdout and "'Customer'" in missing.stdout,
                  any(uid in line and "MISSING-SECTION" in line and "'Customer'" in line for line in report))
        self.assertEqual(caught, (True, True),
                         f"readers that reported the deleted required section (check-one, tropo-validate): {caught}"
                         + quoted(missing.stdout + missing.stderr) + "\n" + "\n".join(report))
        records[0].write_text(finished, encoding="utf-8")
        self.assertEqual(studio.mint("--type", "gadget", "--author", AUTHOR).returncode, 0, "gadget stopped minting")
        # The locked capsule itself: the front door indexed it, so with no full rebuild anywhere
        # in this sequence check-one names no unfilled leg (f015a39b7c1d).
        capsule_check = studio.check_one(capsule_uid)
        self.assertEqual(capsule_check.returncode, 0, "the filled, locked capsule does not pass check-one:"
                         + quoted(capsule_check.stdout + capsule_check.stderr))
        self.assertNotIn("INCOMPLETE-LEG", capsule_check.stdout)

    @as_assertion
    def test_a_malformed_studio_capsule_is_reported_by_file_and_reason_and_every_other_type_still_mints(self):
        studio = self.sequence_studio("malformed")
        studio.write("vault/capsules/acme-garbled.capsule.md",
                     "---\nuid: 'a0a0a0a0'\nname: [garbled\ntype: capsule-definition\n---\n\n# garbled\n")
        studio.add_capsule("nameless", declare_name=False)
        studio.add_capsule("thing", filename="acme-wrong.capsule.md")
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "a malformed Studio capsule stopped the registry for every type:"
                         + quoted(done.stderr))
        malformed = (("acme-garbled.capsule.md", "invalid YAML frontmatter"),
                     ("acme-nameless.capsule.md", "must declare name"),
                     ("acme-wrong.capsule.md", "-thing.capsule.md"))
        for fname, reason in malformed:
            self.assertTrue(any(fname in line and reason in line for line in done.stderr.splitlines()),
                            f"{fname} was not reported by file and reason:" + quoted(done.stderr))
        minted = studio.mint("--type", "gadget", "--author", AUTHOR)
        self.assertEqual(minted.returncode, 0, "gadget stopped minting beside a malformed capsule:" + quoted(minted.stderr))
        listed = set(studio.mint("--list-types").stdout.split())
        self.assertIn("gadget", listed)
        self.assertEqual(listed & {"nameless", "thing", "wrong", "garbled"}, set(), "a malformed capsule's type mints")
        report = section_lines(studio.validate(), STUDIO_SECTION)
        for fname, _reason in malformed:
            self.assertTrue(any(line.startswith("[ERROR]") and fname in line for line in report),
                            f"tropo-validate did not name {fname} as an ERROR: " + "\n".join(report))

    @as_assertion
    def test_a_same_origin_collision_stops_the_run_naming_both_and_fixing_it_recovers(self):
        studio = self.sequence_studio("collision")
        studio.add_capsule("case")
        self.assertEqual(studio.generate().returncode, 0)
        registry = studio.capsules / "mint-registry.json"
        before = registry.read_bytes()
        twin = studio.add_capsule("case", prefix="beta")
        done = studio.generate()
        self.assertNotEqual(done.returncode, 0, "two Studio capsules declaring case did not stop the run")
        for fname in ("acme-case.capsule.md", "beta-case.capsule.md"):
            self.assertIn(fname, done.stderr, "the refusal does not name both files:" + quoted(done.stderr))
        self.assertEqual(registry.read_bytes(), before, "the refused run rewrote the committed registry")
        stopped = studio.mint("--type", "gadget", "--author", AUTHOR)
        self.assertNotEqual(stopped.returncode, 0, "gadget minted while two Studio capsules declare case")
        self.assertIn("duplicate capsule type 'case'", stopped.stderr, quoted(stopped.stderr))
        # The fix: the beta capsule declares a type of its own. Regenerating recovers every type.
        twin.unlink()
        (studio.capsules / "templates" / "beta-case.template.md").unlink()
        studio.add_capsule("ticket", prefix="beta")
        recovered = studio.generate()
        self.assertEqual(recovered.returncode, 0, "fixing the capsule and regenerating did not recover:"
                         + quoted(recovered.stderr))
        for type_name in ("gadget", "case", "ticket"):
            done = studio.mint("--type", type_name, "--author", AUTHOR)
            self.assertEqual(done.returncode, 0, f"{type_name} does not mint after the recovery:" + quoted(done.stderr))
        # Two TROPO capsules declaring one name stop the run too, naming both.
        tropo = Studio("tropo-collision")
        self.addCleanup(tropo.close)
        tropo.add_capsule("case", prefix="tropo", declare_name=False, locked_by=None, locked_at=None)
        tropo.add_capsule("case", prefix="tropo", filename="tropo-case-legacy.capsule.md",
                          locked_by=None, locked_at=None)
        done = tropo.generate()
        self.assertNotEqual(done.returncode, 0, "two Tropo capsules declaring case did not stop the run")
        for fname in ("tropo-case.capsule.md", "tropo-case-legacy.capsule.md"):
            self.assertIn(fname, done.stderr, quoted(done.stderr))

    @as_assertion
    def test_a_studio_and_a_tropo_capsule_declaring_one_name_never_stop_the_run(self):
        studio = self.sequence_studio("crossorigin")
        # Capsules only: a hand-written index (plant_local_case's records) would replace the
        # real one this Studio's own rebuild wrote.
        studio.add_capsule("case", section="Customer")
        arrive_tropo_case(studio)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "a Studio/Tropo collision stopped the run:" + quoted(done.stderr))
        self.assertTrue(any("acme-case.capsule.md" in line and "tropo-case.capsule.md" in line
                            for line in done.stderr.splitlines()), quoted(done.stderr))
        for type_name in ("gadget", "case"):
            minted = studio.mint("--type", type_name, "--author", AUTHOR)
            self.assertEqual(minted.returncode, 0, f"{type_name} stopped minting:" + quoted(minted.stderr))

    @as_assertion
    def test_a_locked_studio_capsules_row_problem_stays_local(self):
        """The correction (builder A's flag, the spec's risk list): only a same-origin
        collision stops the run. A locked Studio capsule with any row-level problem is
        skipped, named by file and reason on the generator's stderr and as a validator
        ERROR, and does not mint; every other type mints, and the registry is byte for
        byte the registry of the Studio without it."""
        studio = self.sequence_studio("rowlocal")
        registry = studio.capsules / "mint-registry.json"
        clean = registry.read_bytes()
        for name, _how, _reason in ROW_PROBLEMS:
            plant_row_problem(studio, name)
        done = studio.generate()
        self.assertEqual(done.returncode, 0, "a locked Studio capsule's row-level problem stopped the registry for "
                         "every type:" + quoted(done.stderr))
        self.assertEqual(registry.read_bytes(), clean, "the registry for every other type is not byte-identical "
                         "to the registry of the Studio without the broken capsules")
        failures = []
        report = section_lines(studio.validate(), STUDIO_SECTION)
        for name, how, reason in ROW_PROBLEMS:
            fname = f"acme-{name}.capsule.md"
            said = [line for line in done.stderr.splitlines() if fname in line]
            if not any(reason in line for line in said):
                failures.append(f"{fname} ({how}) is not reported by file and reason {reason!r} on stderr")
            refused = studio.mint("--type", name, "--author", AUTHOR)
            if refused.returncode == 0:
                failures.append(f"{fname} ({how}): its type minted")
            elif fname not in refused.stderr or reason not in refused.stderr:
                failures.append(f"{fname} ({how}): the mint refused without naming the file and reason:"
                                + quoted(refused.stderr, 600))
            if not any(line.startswith("[ERROR]") and fname in line for line in report):
                failures.append(f"{fname} ({how}): tropo-validate does not report it as an ERROR")
        self.assertEqual(failures, [], "a locked Studio capsule's row-level problem is not local to it:\n"
                         + "\n".join(failures))
        minted = studio.mint("--type", "gadget", "--author", AUTHOR)
        self.assertEqual(minted.returncode, 0, "gadget stopped minting beside the broken capsules:" + quoted(minted.stderr))
        listed = set(studio.mint("--list-types").stdout.split())
        self.assertIn("gadget", listed)
        self.assertEqual(listed & {name for name, _how, _reason in ROW_PROBLEMS}, set(), "a broken capsule's type mints")
        # Fixing one and regenerating recovers it, and only it.
        template = studio.capsules / "templates" / "acme-drifted.template.md"
        capsule = studio.capsules / "acme-drifted.capsule.md"
        capsule.write_text(re.sub(r"(?m)^mint_template_sha256: \S+$",
                                  "mint_template_sha256: " + hashlib.sha256(template.read_bytes()).hexdigest(),
                                  capsule.read_text(encoding="utf-8")), encoding="utf-8")
        fixed = studio.generate()
        self.assertEqual(fixed.returncode, 0, quoted(fixed.stderr))
        self.assertEqual(studio.mint("--type", "drifted", "--author", AUTHOR).returncode, 0,
                         "fixing the drifted capsule and regenerating did not recover it")

    @as_assertion
    def test_a_tropo_capsules_row_problem_still_stops_the_run(self):
        """The guard on the correction: a broken shipped capsule still fails the build
        loudly, and the refused run rewrites nothing."""
        failures = []
        for name, how, reason in ROW_PROBLEMS:
            studio = Studio(f"tropofatal-{name}")
            try:
                self.assertEqual(studio.generate().returncode, 0)
                before = (studio.capsules / "mint-registry.json").read_bytes()
                plant_row_problem(studio, name, prefix="tropo")
                done = studio.generate()
                if done.returncode == 0:
                    failures.append(f"tropo-{name} ({how}): the run went on")
                elif reason not in done.stderr:
                    failures.append(f"tropo-{name} ({how}): refused without its reason {reason!r}:"
                                    + quoted(done.stderr, 400))
                if (studio.capsules / "mint-registry.json").read_bytes() != before:
                    failures.append(f"tropo-{name} ({how}): the refused run rewrote the registry")
            finally:
                studio.close()
        self.assertEqual(failures, [], "a tropo- capsule's row-level problem no longer stops the run:\n"
                         + "\n".join(failures))


# ===================================================== AC1 (e) ===================

class AmendedCapsuleRowsAreExcusedOnlyInTheirIdentity(unittest.TestCase):
    """AC1 (e), Argus A215's ruling on f015f64867df (9 October 2026): the frozen baseline cannot take
    a legitimate later capsule amendment, so a row whose capsule file differs from the baseline's
    `capsule_sha256` is excused in `capsule_sha256` and `capsule_version` ONLY, its new sha must be the
    file's own, and a capsule unchanged since the baseline stays byte-identical. Pure: a constructed
    baseline row, a constructed current row and one capsule file in a scratch root.

        python3 -B vault/tools/tests/test_studio_authored_types_f015219a69e7.py AmendedCapsuleRowsAreExcusedOnlyInTheirIdentity
    """

    PATH = "vault/capsules/tropo-widget.capsule.md"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="studio-types-amended-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "vault" / "capsules").mkdir(parents=True)
        (self.root / self.PATH).write_text("---\nversion: '1.1'\nstatus: locked\nmint_mode: human\n---\nA capsule as amended after the baseline.\n",
                                          encoding="utf-8")
        self.file_sha = hashlib.sha256((self.root / self.PATH).read_bytes()).hexdigest()
        self.old = {"capsule_path": self.PATH, "capsule_sha256": "0" * 64, "capsule_version": "1.0",
                    "mint_mode": "human", "mint_output_home": "vault/files",
                    "mint_template": "vault/capsules/templates/widget.template.md",
                    "mint_template_sha256": "1" * 64, "mint_template_version": "1.1", "type": "widget"}

    def classify(self, old: dict, new: dict):
        return classify_registry_delta({"source": OLD_SOURCE, "types": [old]},
                                       {"source": OLD_SOURCE, "types": [new]}, self.root)

    def test_a_capsule_amended_since_the_baseline_moves_only_its_identity_keys(self):
        new = dict(self.old, capsule_sha256=self.file_sha, capsule_version="1.1")
        observed, problems = self.classify(self.old, new)
        self.assertEqual(problems, [], "an amended capsule's identity keys were not excused")
        self.assertEqual(observed, {"e"})

    def test_an_unchanged_capsule_stays_byte_identical(self):
        old = dict(self.old, capsule_sha256=self.file_sha)          # the baseline already holds the file's sha
        observed, problems = self.classify(old, dict(old, capsule_version="1.1"))
        self.assertTrue(problems, "an unchanged capsule's row moved and was excused")
        self.assertNotIn("e", observed)

    def test_an_amended_capsule_may_not_move_any_other_key(self):
        for key, value in (("mint_mode", "disabled"), ("mint_template_sha256", "2" * 64), ("mint_template_version", "9.9"),
                           ("mint_output_home", "vault/elsewhere"), ("mint_blocked", "capsule status draft")):
            with self.subTest(key=key):
                new = dict(self.old, capsule_sha256=self.file_sha, capsule_version="1.1", **{key: value})
                observed, problems = self.classify(self.old, new)
                self.assertTrue(problems, f"an amended capsule's row moved a key outside its identity and was excused: {key}")
                self.assertNotIn("e", observed)

    def test_the_new_sha_must_be_the_capsule_files_own(self):
        new = dict(self.old, capsule_sha256="2" * 64, capsule_version="1.1")
        observed, problems = self.classify(self.old, new)
        self.assertTrue(problems, "a row whose sha is not the capsule file's own was excused")
        self.assertNotIn("e", observed)

    def test_the_new_version_must_be_the_capsule_files_own(self):
        """Metis G153's probe: the file says version 1.1, the sha is the file's, the row says 9.9."""
        for wrong in ("9.9", "1.0", "", "1.1.0"):
            with self.subTest(row_version=wrong):
                new = dict(self.old, capsule_sha256=self.file_sha, capsule_version=wrong)
                observed, problems = self.classify(self.old, new)
                self.assertTrue(problems, f"a row whose capsule_version is not the capsule file's own was excused: {wrong!r}")
                self.assertNotIn("e", observed)


class AmendedTemplateRowsAreExcusedOnlyInTheirHashes(unittest.TestCase):
    """AC1 (f): exercise the real amended project against the unchanged historical row."""

    def setUp(self):
        self.studio = Studio("template-amendment", real_capsules=True)
        self.addCleanup(self.studio.close)
        self.old = registry_rows(load_baseline(self))["project"]
        done = self.studio.generate()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.new = registry_rows(self.studio.registry())["project"]

    def classify(self, old=None, new=None):
        return classify_registry_delta({"types": [self.old if old is None else old]},
                                       {"types": [self.new if new is None else new]}, self.studio.root)

    def test_real_project_template_amendment_is_the_optional_f_allowance(self):
        self.assertNotEqual(self.old["mint_template_sha256"], self.new["mint_template_sha256"])
        self.assertFalse(_capsule_amended_since_baseline(self.old, self.new, self.studio.root),
                         "the old (e) allowance unexpectedly accepts the template amendment")
        self.assertEqual(self.classify(), ({"e", "f"}, []))

    def test_wrong_template_hash_is_not_excused(self):
        observed, problems = self.classify(new=dict(self.new, mint_template_sha256="0" * 64))
        self.assertTrue(problems, "a wrong template hash was excused")
        self.assertNotIn("f", observed)

    def test_no_unrelated_field_may_drift(self):
        # Test every other existing key, a removed key, and an added key.
        for key in set(self.new) - set(TEMPLATE_AMENDMENT_KEYS):
            with self.subTest(key=key):
                wrong = "vault/capsules/tropo-other.capsule.md" if key == "capsule_path" else "unrelated-drift"
                observed, problems = self.classify(new=dict(self.new, **{key: wrong}))
                self.assertTrue(problems, f"unrelated field drift was excused: {key}")
                self.assertNotIn("f", observed)
        for new in (dict(self.new, unexpected="drift"),
                    {k: v for k, v in self.new.items() if k != "mint_template_version"}):
            self.assertTrue(self.classify(new=new)[1], "an added or removed field was excused")

    def test_a_template_amendment_with_a_bump_and_a_wrong_capsule_hash_is_not_excused(self):
        """Metis G161's provisional ruling, 8 December 2026 (evt 2674): on the combined (e)+(f) path, a wrong
        capsule hash is still a problem."""
        observed, problems = self.classify(new=dict(self.new, capsule_sha256="0" * 64))
        self.assertTrue(problems, "a wrong capsule hash was excused")
        self.assertFalse(observed & {"e", "f"}, observed)

    def test_a_template_amendment_with_a_version_the_capsule_does_not_carry_is_not_excused(self):
        """The capsule half's own check: the template half already refuses a wrong hash, so only the version shows
        that the combined path still judges the capsule."""
        observed, problems = self.classify(new=dict(self.new, capsule_version="9.9"))
        self.assertTrue(problems, "a version the capsule does not declare was excused")
        self.assertFalse(observed & {"e", "f"}, observed)

    def test_unchanged_template_cannot_claim_f(self):
        old = dict(self.old, mint_template_sha256=self.new["mint_template_sha256"])
        self.assertNotIn("f", self.classify(old=old)[0])

    def test_wrong_capsule_hash_is_not_excused(self):
        self.assertTrue(self.classify(new=dict(self.new, capsule_sha256="0" * 64))[1])

    def test_capsule_must_reference_the_actual_template_and_hash(self):
        capsule = self.studio.root / self.old["capsule_path"]
        original = capsule.read_text(encoding="utf-8")
        for key, wrong in (("mint_template", "vault/capsules/templates/other.template.md"),
                           ("mint_template_sha256", "0" * 64)):
            with self.subTest(key=key):
                changed, count = re.subn(rf"^{key}:.*$", f"{key}: {wrong}", original, flags=re.MULTILINE)
                self.assertEqual(count, 1)
                capsule.write_text(changed, encoding="utf-8")
                new = dict(self.new, capsule_sha256=hashlib.sha256(capsule.read_bytes()).hexdigest())
                self.assertTrue(self.classify(new=new)[1], f"wrong capsule {key} was excused")


# ============================================================ controls =========

CONTROLS = {
    # AC1 (e): the key comparison removed; an amended capsule's row may then move any key.
    "amended-capsule-excused-in-any-key": dict(
        edits=[("tests/test_studio_authored_types_f015219a69e7.py",
                "    return {k: v for k, v in old.items() if k not in AMENDMENT_KEYS} == \\\n"
                "        {k: v for k, v in new.items() if k not in AMENDMENT_KEYS}\n",
                "    return True\n")],
        classes=["AmendedCapsuleRowsAreExcusedOnlyInTheirIdentity"],
        phrases=["moved a key outside its identity and was excused"]),
    # AC1 (e): the unchanged-capsule guard removed; a row whose capsule did not change is excused too.
    "unchanged-capsule-excused": dict(
        edits=[("tests/test_studio_authored_types_f015219a69e7.py",
                '    if old.get("capsule_sha256") == actual:\n        return False\n',
                "")],
        classes=["AmendedCapsuleRowsAreExcusedOnlyInTheirIdentity"],
        phrases=["an unchanged capsule's row moved and was excused"]),
    # AC1 (e): the version comparison removed; a row carrying a capsule_version that is not the file's own is excused.
    "amended-version-not-the-files-own": dict(
        edits=[("tests/test_studio_authored_types_f015219a69e7.py",
                '    if not isinstance(fm, dict) or new.get("capsule_version") != str(fm.get("version", "")):\n        return False\n',
                "")],
        classes=["AmendedCapsuleRowsAreExcusedOnlyInTheirIdentity"],
        phrases=["a row whose capsule_version is not the capsule file's own was excused"]),
    # AC1 (e): the file-sha check removed; a row carrying a sha that is not the capsule's own is excused.
    "foreign-sha-excused": dict(
        edits=[("tests/test_studio_authored_types_f015219a69e7.py",
                '    if new.get("capsule_sha256") != actual:\n        return False\n',
                "")],
        classes=["AmendedCapsuleRowsAreExcusedOnlyInTheirIdentity"],
        phrases=["a row whose sha is not the capsule file's own was excused"]),
    # AC1: the glob put back to Tropo's own files; the Studio-prefixed type disappears.
    "glob-only-tropo": dict(
        edits=[("lib/template_leg.py",
                'CAPSULE_DISCOVERY_GLOB = "*.capsule.md"\n',
                'CAPSULE_DISCOVERY_GLOB = "tropo-*.capsule.md"\n')],
        classes=["StudioPrefixedCapsuleIsFound"],
        phrases=["the Studio-prefixed type widget is not"]),
    # AC1: the old top-level source text kept while the discovery widened.
    "stale-source-metadata": dict(
        edits=[("lib/template_leg.py",
                '        "source": REGISTRY_SOURCE,\n',
                '        "source": "vault/capsules/tropo-*.capsule.md frontmatter",\n')],
        classes=["StudioPrefixedCapsuleIsFound"],
        phrases=["does not describe the discovery performed"]),
    # AC6: the resolver given back its tropo-only form; the planted instance reads clean.
    "resolver-only-tropo": dict(
        edits=[("lib/template_leg.py",
                "    governing = effective_capsule(vault_root, type_name)\n"
                "    if governing is not None:\n"
                "        return governing.path\n",
                "")],
        classes=["GenericVerificationResolvesStudioTypes"],
        phrases=["reported the planted malformed widget instance clean"]),
    # AC2: the generator made to require the image manifest; build staging has none yet.
    "registry-reads-the-manifest": dict(
        edits=[("lib/template_leg.py",
                "    discovery = discover_capsules(vault_root)\n"
                "    if discovery.missing_dir:\n"
                '        raise TemplateLegError(f"capsule directory is missing at {CAPSULES_REL}")\n',
                '    json.loads((vault_root / "tropo-image-manifest.json").read_text(encoding="utf-8"))\n'
                "    discovery = discover_capsules(vault_root)\n"
                "    if discovery.missing_dir:\n"
                '        raise TemplateLegError(f"capsule directory is missing at {CAPSULES_REL}")\n')],
        classes=["NamesDoNotCollide"],
        phrases=["the build-staging context (no manifest yet) refused"]),
    # AC2: the same-origin check removed; the first of two Studio capsules wins silently.
    "same-origin-first-wins": dict(
        edits=[("lib/template_leg.py",
                "        same = studio if len(studio) > 1 else tropo if len(tropo) > 1 else None\n",
                "        same = None\n")],
        classes=["NamesDoNotCollide"],
        phrases=["two Studio capsules declaring case were silently accepted"]),
    # AC6: the every-capsule glob restored in BOTH lifecycle loaders.
    "lifecycle-glob-all": dict(
        edits=[("lib/lifecycle_pairing.py",
                "    for capsule_path in sorted(capsules_dir.glob(_template_leg.TROPO_CAPSULE_GLOB)):\n",
                '    for capsule_path in sorted(capsules_dir.glob("*.capsule.md")):\n'),
               ("lib/lifecycle_machine.py",
                "    for path in sorted(capsules_dir.glob(_template_leg.TROPO_CAPSULE_GLOB)):\n",
                '    for path in sorted(capsules_dir.glob("*.capsule.md")):\n')],
        classes=["UnsupportedLifecycleIsNotRegistered"],
        phrases=["registered under its prefixed filename"]),
    # AC6: the tropo- filename filter kept, the effective-capsule check dropped, in both loaders.
    "loaders-ignore-the-resolver": dict(
        edits=[("lib/lifecycle_pairing.py",
                "        if not _template_leg.is_effective_capsule(vault_root, capsule_path):\n"
                "            continue\n",
                ""),
               ("lib/lifecycle_machine.py",
                "        if not _template_leg.is_effective_capsule(vault_root, path):\n"
                "            continue\n",
                "")],
        classes=["InactiveTropoTwinDoesNotGovern"],
        phrases=["unknown-status finding on the local case records"]),
    # AC6: the enum reader reads tropo-<type> again, whatever governs the type.
    "enum-reader-reads-the-twin": dict(
        edits=[("9e7003b1.py",
                "        path = _template_leg.capsule_path_for_type(VAULT_ROOT, entry_type)\n",
                '        path = VAULT_ROOT / "vault" / "capsules" / f"tropo-{entry_type}.capsule.md"\n')],
        classes=["InactiveTropoTwinDoesNotGovern"],
        phrases=["the enum reader enforced the inactive Tropo twin's status enum"]),
    # AC10: a locked Studio capsule outranked by the Tropo twin the moment it arrives.
    "tropo-wins-on-arrival": dict(
        edits=[("lib/template_leg.py",
                '    if studio and status == "locked":\n        return 0\n',
                '    if studio and status == "locked":\n        return 2\n')],
        classes=["AdoptionAndRollbackKeepRecords"],
        phrases=["reported invalid once the Tropo twin arrived"]),
    # AC10: ONE caller (the registry generator) prefers the Tropo capsule.
    "resolver-order-differs": dict(
        edits=[("lib/template_leg.py",
                "        governing = effective_capsule(vault_root, decl.name)\n",
                "        governing = next((d for d in discovery.declarations if d.name == decl.name"
                " and d.origin == ORIGIN_TROPO), None) or effective_capsule(vault_root, decl.name)\n")],
        classes=["AdoptionAndRollbackKeepRecords"],
        phrases=["callers disagree on the capsule that governs case"]),
    # AC10: a Studio/Tropo collision made a refusal; every other type stops minting.
    "refuse-on-collision": dict(
        edits=[("lib/template_leg.py",
                "    stop_on = discovery.refusals\n",
                "    stop_on = {**discovery.refusals, **{c.name: c.describe() for c in discovery.collisions}}\n")],
        classes=["AdoptionAndRollbackKeepRecords"],
        phrases=["stopped on a Studio/Tropo collision"]),
    # AC10 / AC3 (Talos T109, from a mutant that survived builder A's tests): `active` on a STUDIO capsule is not the
    # principal's lock, so it must not rank as a locked Studio capsule.
    "active-studio-ranks-as-locked": dict(
        edits=[("lib/template_leg.py",
                "    if studio and status == \"locked\":\n        return 0\n",
                "    if studio and status in (\"locked\", \"active\"):\n        return 0\n")],
        classes=["AdoptionAndRollbackKeepRecords"],
        phrases=["an active Studio capsule is a status the order does not name"]),
    # AC7 (builder D): edit 7 reverted alone: the capsule's Intent no longer says Studios
    # are encouraged to author their own types. The anchor is the paragraph itself, once.
    "intent-paragraph-reverted": dict(
        edits=[("../capsules/tropo-capsule-definition.capsule.md",
                "**Studios are encouraged to author their own types.** A Studio's own type is a "
                "capsule document in that Studio's `vault/capsules/`, named with the Studio's own "
                "prefix and never `tropo-` (`<prefix>-<type>.capsule.md`, declaring `name: <type>`: "
                "Tropo owns the `tropo-` prefix, and an upgrade overwrites it), and **the Studio's "
                "principal** locks it (Mike in this Studio); until that lock it is a draft and mints "
                "nothing a reader will trust. A locked Studio type stays the Studio's own, and Tropo "
                "may adopt one by renaming it to `tropo-<type>`.\n\n",
                "")],
        classes=["SayItAndSayHow"],
        phrases=["the Intent gained 0 paragraph(s), not exactly one"]),
    # AC7 (builder D): edit 6 reverted alone, in the in-capsule scaffold only: its status
    # comment says Mike's lock again, and the template file and the scaffold now disagree.
    "scaffold-comment-says-mike": dict(
        edits=[("../capsules/tropo-capsule-definition.capsule.md",
                "# the principal's lock flips this; mint refuses a draft type\n",
                "# Mike's lock flips this; mint refuses draft types\n")],
        classes=["SayItAndSayHow"],
        phrases=["the in-capsule scaffold does not say the principal's lock flips the status",
                 "the template file and the in-capsule scaffold disagree"]),
    # AC7/AC11 (builder D): a ninth region edited (one word of the Inheritance section):
    # the hunk-by-hunk comparison against the 1.2 snapshot names it.
    "ninth-region-edited": dict(
        edits=[("../capsules/tropo-capsule-definition.capsule.md",
                "the two roots are complementary, not nested:",
                "the two roots are complementary and not nested:")],
        classes=["SayItAndSayHow"],
        phrases=["a ninth region changed, or one edit is missing"]),
    # ---- builder B (AC1 (c), AC3, AC4, AC5, AC7's refusal half) ----
    # AC1: mint_blocked added to EVERY blocked row, a draft or retired capsule that
    # declares no mode included; A's classifier must refuse the real tree's draft rows.
    "annotate-every-draft-row": dict(
        edits=[("lib/template_leg.py",
                '        if mint_mode != "disabled":\n            row["mint_blocked"] = gate_reason\n',
                '        if True:\n            row["mint_blocked"] = gate_reason\n')],
        classes=["StudioPrefixedCapsuleIsFound"],
        phrases=["AC1 (c) does not allow it"]),
    # AC3: the gate stops reading the capsule's status; the draft mints a record in vault/files.
    "ignore-capsule-status": dict(
        edits=[("lib/template_leg.py",
                "    gate_reason = mint_blocked_reason(decl)\n",
                "    gate_reason = None\n")],
        classes=["DraftsDoNotMint"],
        phrases=["the draft gate ignores the capsule's status"]),
    # AC3: status active accepted on a Studio capsule; the hand-written active fixture mints.
    "active-counts-for-studio": dict(
        edits=[("lib/template_leg.py",
                'STUDIO_MINTING_STATUSES = frozenset({"locked"})\n',
                'STUDIO_MINTING_STATUSES = frozenset({"locked", "active"})\n')],
        classes=["DraftsDoNotMint"],
        phrases=["the hand-written active Studio capsule handmade minted"]),
    # AC3: the plant route offered in a retired capsule's refusal.
    "plant-cure-for-retired": dict(
        edits=[("lib/template_leg.py",
                "    if decl.status == PLANT_STATUS:\n",
                '    if decl.status in (PLANT_STATUS, "retired"):\n')],
        classes=["DraftsDoNotMint"],
        phrases=["the refusal for the retired relic offers the plant route"]),
    # AC4: the plant test writes into the canonical home instead of the workspace.
    "plant-test-writes-canonical": dict(
        edits=[("tropo-mint-id.py",
                "        target_dir = resolved_output_dir\n",
                "        target_dir = canonical_target_dir\n")],
        classes=["DraftPlantTestRuns"],
        phrases=["the untouched-canonical assertion fails"]),
    # AC4: the plant binding taken from the draft's disabled row, which carries none.
    "plant-binding-from-registry": dict(
        edits=[("lib/template_leg.py",
                "    plant_binding = _validated_binding(vault_root, governing, declared)\n",
                "    plant_binding = dict(row)\n")],
        classes=["DraftPlantTestRuns"],
        phrases=["the plant test for the draft widget failed to load its template"]),
    # AC5: the reserved prefix let through, in any case.
    "allow-tropo-prefix": dict(
        edits=[("tropo-mint-id.py",
                '    return folded == "tropo" or folded.startswith("tropo-")\n',
                "    return False\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["a file an upgrade would overwrite"]),
    # AC5: the leg incompleteness findings made silent; the scaffold reads as finished.
    "scaffold-reads-complete": dict(
        edits=[("lib/template_leg.py", "    return unfilled\n", "    return []\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["as complete"]),
    # AC7: the bare refusal back: nothing says this Studio may propose the type, or how.
    "silent-refusal": dict(
        edits=[("lib/template_leg.py",
                '    return ("This Studio may propose a type of its own: `tropo-mint-id.py --type capsule-definition "\n',
                '    return "" and ("This Studio may propose a type of its own: `tropo-mint-id.py --type capsule-definition "\n')],
        classes=["SayItAndSayHow"],
        phrases=["does not say this Studio may propose the type and how"]),
    # ---- builder C (AC8, AC9 and the correction) ----
    # AC8: the template's sha256 never compared; the drift fixture is wrongly listed as eligible.
    "eligible-without-evidence": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    if str(declared) != actual:\n",
                "    if False:\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["drifted is wrongly listed as eligible"]),
    # AC8: an undeclared capsule_kind guessed as instance-type (the capsule of capsules'
    # default, an inference); the unresolvable fixture is listed as eligible.
    "guess-on-unresolved": dict(
        edits=[("tropo-generate-mint-registry.py",
                '    kind = fm.get("capsule_kind")\n',
                '    kind = fm.get("capsule_kind", "instance-type")\n')],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["unkinded is wrongly listed as eligible"]),
    # AC9: the regeneration after the lock skipped (the sequence's own step, in this file's
    # copy); the final mint refuses as stale. The anchor is split here so it occurs once.
    "skip-regeneration": dict(
        edits=[("tests/test_studio_authored_types_f015219a69e7.py",
                '        self.regenerate(studio, "after the ' 'lock")\n',
                "")],
        classes=["ScaffoldFillPlantLockMint"],
        phrases=["the final mint of the locked widget refused", "is stale"]),
    # The correction: a Studio capsule's row-level problem made fatal again, as for a tropo- one.
    "studio-row-problem-fatal": dict(
        edits=[("lib/template_leg.py",
                "            if decl.origin != ORIGIN_STUDIO:\n                raise\n",
                "            raise\n")],
        classes=["ScaffoldFillPlantLockMint"],
        phrases=["a locked Studio capsule's row-level problem stopped the registry for every type"]),
    # ---- T110, from my own mutants of builder C and a row fuzz (the five ROW_PROBLEMS rows) ----
    # The correction no longer catches an unreadable companion (a bare OSError out of read_bytes).
    "row-problem-oserror-uncaught": dict(
        edits=[("lib/template_leg.py",
                "_ROW_PROBLEMS = (TemplateLegError, OSError, ValueError)\n",
                "_ROW_PROBLEMS = (TemplateLegError, ValueError)\n")],
        classes=["ScaffoldFillPlantLockMint"],
        phrases=["a locked Studio capsule's row-level problem stopped the registry for every type"]),
    # The correction no longer catches a bare ValueError (a null byte, a character the file
    # system cannot encode): one such capsule stops the registry for every type.
    "row-problem-valueerror-uncaught": dict(
        edits=[("lib/template_leg.py",
                "_ROW_PROBLEMS = (TemplateLegError, OSError, ValueError)\n",
                "_ROW_PROBLEMS = (TemplateLegError, OSError)\n")],
        classes=["ScaffoldFillPlantLockMint"],
        phrases=["a locked Studio capsule's row-level problem stopped the registry for every type"]),
    # A mint_mode that is a list or mapping reaches the set lookup unchecked: an unhashable TypeError.
    "mint-mode-shape-unchecked": dict(
        edits=[("lib/template_leg.py",
                "    if not isinstance(mint_mode, str) or mint_mode not in MINT_MODES:\n",
                "    if mint_mode not in MINT_MODES:\n")],
        classes=["ScaffoldFillPlantLockMint"],
        phrases=["a locked Studio capsule's row-level problem stopped the registry for every type"]),
    # AC8: an undeclared mint_template_sha256 compared as the string 'None': it reads as a drift.
    "undeclared-sha256-reads-as-drift": dict(
        edits=[("tropo-generate-mint-registry.py",
                '    if declared in (None, ""):\n        return None, shown, [f"unresolved:',
                '    if False:\n        return None, shown, [f"unresolved:')],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["unhashed: reasons"]),
    # AC2, the spec's "compare only against the first file": the collision check looks only at
    # the capsules of the first capsule's origin; a Tropo twin that sorts first hides two
    # Studio capsules declaring one name.
    "collision-compares-first-file-only": dict(
        edits=[("lib/template_leg.py",
                "        same = studio if len(studio) > 1 else tropo if len(tropo) > 1 else None\n",
                "        same = [d for d in group if d.origin == group[0].origin]\n"
                "        same = same if len(same) > 1 else None\n")],
        classes=["NamesDoNotCollide"],
        phrases=["silently accepted beside a Tropo twin that sorts first"]),
    # ---- builder S2 (T110 round 2): AC8's verifier evidence, one control per branch of the
    # generic leg's derivation in the caller (_verifier_evidence), never in the helper ----
    # placeholders-seen: the raw REQUIRED-marker count back in place of what
    # find_required_placeholders sees; quoted's code-spanned marker counts again.
    "verifier-placeholders-seen": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    if checks.placeholders:\n",
                "    if template_leg.REQUIRED_PLACEHOLDER_RE.findall(leg.scaffold):\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["quoted's evidence names a REQUIRED placeholder check-one never sees"]),
    # The placeholder branch dropped: placeheld (its section grandfathered) loses its verifier.
    "verifier-placeholder-branch": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    if checks.placeholders:\n",
                "    if False:\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["placeheld is not verified by the REQUIRED placeholder"]),
    # The section branch dropped: quoted (its one marker unseen) loses its verifier.
    "verifier-section-branch": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    if checks.sections and checks.sections_judged:\n",
                "    if False:\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["quoted is not verified by its required section 'Customer'"]),
    # The enum branch dropped: hinted (no REQUIRED marker at all) loses its verifier.
    "verifier-enum-branch": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    if checks.enum_hints:\n",
                "    if False:\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["hinted is not verified by its enum hint"]),
    # The grandfather gate dropped: a section no instance is judged on counts; grandfathered verifies.
    "verifier-grandfather": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    if checks.sections and checks.sections_judged:\n",
                "    if checks.sections:\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["grandfathered is wrongly listed as verified"]),
    # The REQUIRED-marker-count-only derivation restored (4951af689's, with its own words);
    # witness (i), hinted, is a false 'no verifier' again.
    "verifier-marker-count-only": dict(
        edits=[("tropo-generate-mint-registry.py",
                "    checks = template_leg.generic_content_checks(leg)\n",
                "    count = len(template_leg.REQUIRED_PLACEHOLDER_RE.findall(leg.scaffold))\n"
                "    if count:\n"
                '        return (f"verified by the generic leg ({count} REQUIRED placeholder(s) in {source}, '
                'each checked "\n'
                '                "on every instance)"), None\n'
                '    return None, unread + f"the generic leg {source} carries no REQUIRED placeholder, so it '
                'would pass any instance"\n'
                "    checks = template_leg.generic_content_checks(leg)\n")],
        classes=["EligibilityIsReportedOnEvidence"],
        phrases=["hinted is not verified by its enum hint"]),
    # ---- T110 builder S1: the fresh scaffold indexed at once (f015a39b7c1d, review 342 item 1) ----
    # Metis's control: the full-rebuild-only path restored. The front door no longer refreshes
    # the capsule's row (the caller mutated, not the freshener); check-one goes back to "not found"
    # straight after the scaffold, in AC5's witness and in AC9's sequence alike.
    "door-full-rebuild-only": dict(
        edits=[("tropo-mint-id.py",
                "            code = freshener.freshen_one(uid, root)\n",
                "            code = 0\n")],
        classes=["FrontDoorScaffoldsADraft", "ScaffoldFillPlantLockMint"],
        phrases=["check-one cannot see the fresh scaffold without a full rebuild",
                 "the filled, locked capsule does not pass check-one"]),
    # The front door refreshes by a hidden FULL rebuild instead of the one incremental door.
    "door-runs-a-full-rebuild": dict(
        edits=[("tropo-mint-id.py",
                "            code = freshener.freshen_one(uid, root)\n",
                "            code = freshener.rebuild_index(root, True)\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the front door's index refresh was not exactly one incremental write"]),
    # The --only resolver's capsule-home branch removed: a capsule's uid resolves to nothing again.
    "only-misses-the-capsule-home": dict(
        edits=[("tropo-rebuild-index.py",
                "                capsule_matches = _capsule_home_sources(uid, vault_root)\n",
                "                capsule_matches = []\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["rebuild --only could not index a capsule under vault/capsules"]),
    # The capsule home probed BEFORE the governed homes: a vault/files uid a capsule shares moves.
    "only-probes-capsules-first": dict(
        edits=[("tropo-rebuild-index.py",
                "        fp = next((candidate for candidate in candidates if candidate.exists()), None)\n",
                "        fp = next(iter(_capsule_home_sources(uid, vault_root)), None) or next(\n"
                "            (candidate for candidate in candidates if candidate.exists()), None)\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["now resolves to the capsule that shares it"]),
    # Two capsules declaring one uid: the first in glob order taken silently.
    "only-takes-the-first-capsule": dict(
        edits=[("tropo-rebuild-index.py",
                "                if len(capsule_matches) > 1:\n",
                "                if False:\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["rebuild --only indexed one of two capsules declaring one uid"]),
    # The printed next steps name the full rebuild again.
    "door-prints-a-full-rebuild": dict(
        edits=[("tropo-mint-id.py",
                '        f"  at any point: python3 vault/tools/tropo-check-one.py {uid} names each leg still unfilled",\n',
                '        f"  at any point: python3 vault/tools/tropo-check-one.py {uid} names each leg still unfilled "\n'
                '        "(once the index holds the capsule: the reviewed tropo-rebuild-index.py, preview then --apply)",\n')],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the front door still prints a full index rebuild as a step"]),
    # F1 (A211's ruling): the printed sequence drops the single-record refresh after the lock, so
    # the capsule's index row would stay draft with nothing telling the principal to refresh it.
    "door-omits-the-index-step": dict(
        edits=[("tropo-mint-id.py",
                '        f"  5. python3 vault/tools/tropo-rebuild-index.py --only {uid}   (the lock is a hand edit, so the "\n'
                '        "capsule\'s index row still says draft until this refreshes it)",\n',
                "")],
        classes=["ScaffoldFillPlantLockMint", "FrontDoorScaffoldsADraft"],
        phrases=["the front door does not print the sequence's commands", "the index refresh after the lock",
                 "the front door names the index refresh 0 times, not once"]),
    # F1: the printed refresh is a full rebuild (--apply), not the one-record refresh the step names.
    "door-prints-the-refresh-as-a-full-rebuild": dict(
        edits=[("tropo-mint-id.py",
                'f"  5. python3 vault/tools/tropo-rebuild-index.py --only {uid}   (the lock is a hand edit, so the "',
                'f"  5. python3 vault/tools/tropo-rebuild-index.py --apply   (the lock is a hand edit, so the "')],
        classes=["ScaffoldFillPlantLockMint", "FrontDoorScaffoldsADraft"],
        phrases=["the index refresh after the lock", "the front door still prints a full index rebuild as a step"]),
    # A refused refresh no longer puts anything back: the capsule and the new registry stay.
    "door-keeps-the-capsule-on-a-failed-refresh": dict(
        edits=[("tropo-mint-id.py",
                "    if code != 0:\n        put_back()\n",
                "    if code != 0:\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the capsule survived a failed index refresh"]),
    # The put-back takes the capsule away but leaves the front door's new registry.
    "door-leaves-its-registry-on-a-failed-refresh": dict(
        edits=[("tropo-mint-id.py",
                "        out_path.unlink(missing_ok=True)\n        if prior is None:\n",
                "        out_path.unlink(missing_ok=True)\n        return\n        if prior is None:\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the mint registry was not put back as it was after a failed index refresh"]),
    # The put-back restores the registry's bytes but not its mode.
    "door-restores-bytes-not-mode": dict(
        edits=[("tropo-mint-id.py",
                "            os.chmod(tmp_name, prior_mode)\n",
                "")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the mint registry was not put back as it was after a failed index refresh"]),
    # Where there was no registry, the put-back leaves the front door's own.
    "door-leaves-a-registry-where-none-was": dict(
        edits=[("tropo-mint-id.py",
                "        if prior is None:\n            registry_path.unlink(missing_ok=True)\n            return\n",
                "        if prior is None:\n            return\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["a failed refresh left a mint registry where there was none"]),
    # A refresh that raises an error is put back but passed on bare, not as the named refusal.
    "door-passes-a-raised-error-on-bare": dict(
        edits=[("tropo-mint-id.py",
                "    except Exception as exc:  # noqa: BLE001 -- put back, then named in the refusal below\n"
                "        code, raised = None, exc\n",
                "")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["raised OSError: the index disk went away"]),
    # An interrupt during the refresh is passed on without putting anything back.
    "door-interrupt-puts-nothing-back": dict(
        edits=[("tropo-mint-id.py",
                "    except BaseException:\n        put_back()\n        raise\n",
                "    except BaseException:\n        raise\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the capsule survived a refresh that raised KeyboardInterrupt"]),
    # The freshener loaded only after the capsule and the registry are written (and outside
    # the put-back): a Studio without the index tool keeps a capsule nothing can index.
    "door-loads-the-freshener-after-writing": dict(
        edits=[("tropo-mint-id.py",
                "    freshener = _load_rebuild_index(root)\n"
                "    registry_path = root / template_leg.MINT_REGISTRY_REL\n",
                "    registry_path = root / template_leg.MINT_REGISTRY_REL\n"),
               ("tropo-mint-id.py",
                "\n    def put_back() -> None:\n",
                "\n    freshener = _load_rebuild_index(root)\n\n    def put_back() -> None:\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["a capsule was left behind in a Studio without the index tool"]),
    # A warning from a refresh that succeeded is swallowed.
    "door-swallows-a-refresh-warning": dict(
        edits=[("tropo-mint-id.py",
                "        print(said_err.getvalue().strip(), file=sys.stderr)\n",
                "        pass\n")],
        classes=["FrontDoorScaffoldsADraft"],
        phrases=["the refresh's warning was swallowed"]),
}


def _copy_tree(dest: Path) -> Path:
    tools = dest / "vault" / "tools"
    tools.mkdir(parents=True)
    for path in TOOLS.glob("*.py"):
        shutil.copy2(path, tools / path.name)
    shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    (tools / "tests").mkdir()
    shutil.copy2(TESTS / "__init__.py", tools / "tests" / "__init__.py")
    shutil.copy2(Path(__file__).resolve(), tools / "tests" / Path(__file__).name)
    shutil.copytree(FIXTURES, tools / "tests" / "fixtures" / FIXTURES.name)
    shutil.copytree(ROOT / "vault" / "capsules", dest / "vault" / "capsules")
    (dest / "vault" / "files").mkdir()   # the human types' mint_output_home
    shutil.copytree(ROOT / ".tropo" / "scripts", dest / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return tools


def _run_classes(tools: Path, classes) -> tuple[int, str]:
    done = subprocess.run([sys.executable, "-B", str(tools / "tests" / Path(__file__).name),
                           *classes, "-v"],
                          cwd=str(tools.parents[1]), capture_output=True, text=True,
                          env=clean_env(), timeout=3600)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_control(name: str) -> int:
    spec = CONTROLS[name]
    originals = {rel: _sha(TOOLS / rel) for rel, _old, _new in spec["edits"]}
    tmp = Path(tempfile.mkdtemp(prefix=f"studio-types-control-{name}-"))

    def _terminate(signum, _frame):
        raise SystemExit(128 + signum)

    previous = signal.signal(signal.SIGTERM, _terminate)
    try:
        tools = _copy_tree(tmp)
        rc, out = _run_classes(tools, spec["classes"])
        if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
            print(out[-4000:])
            print(f"CONTROL VOID {name}: {spec['classes']} is not green unmutated (exit {rc})")
            return 0
        ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
        print(f"baseline: {', '.join(spec['classes'])} green unmutated, ran {ran.group(1) if ran else '?'}")
        for rel, old, new in spec["edits"]:
            target = tools / rel
            text = target.read_text(encoding="utf-8")
            hits = text.count(old)
            if hits != 1:
                print(f"CONTROL VOID {name}: the anchor is found {hits} times in {rel}, not once")
                return 0
            mutated = text.replace(old, new, 1)
            target.write_text(mutated, encoding="utf-8")
            if target.read_text(encoding="utf-8") != mutated or mutated == text:
                print(f"CONTROL VOID {name}: {rel} does not hold the mutation")
                return 0
            print(f"CONTROL APPLIED {name}: {rel}: {old.strip()[:120]!r} -> {new.strip()[:120]!r}")
        rc, out = _run_classes(tools, spec["classes"])
        print(out[-8000:])
        if rc == 0:
            print(f"MISSED {name}: {spec['classes']} stayed green with the mechanism removed")
            return 0
        failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
        errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
        if errors or not failures:
            print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
            return 0
        missing = [phrase for phrase in spec["phrases"] if phrase not in out]
        if missing:
            print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
            return 0
        print(f"CAUGHT {name}: {len(failures)} assertion failure(s): {', '.join(failures)}")
        for phrase in spec["phrases"]:
            said = next(line for line in out.splitlines() if phrase in line)
            print(f"  asserted: {said.strip()[:300]}")
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)
        shutil.rmtree(tmp, ignore_errors=True)
        for rel, digest in originals.items():
            now = _sha(TOOLS / rel)
            state = "untouched" if now == digest else "CHANGED (restore it from git)"
            print(f"original {rel}: {state}")


if __name__ == "__main__":
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            files = sorted({rel for rel, _old, _new in spec["edits"]})
            print(f"{key}: {', '.join(files)} -> {', '.join(spec['classes'])}")
        sys.exit(0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main(verbosity=2)
