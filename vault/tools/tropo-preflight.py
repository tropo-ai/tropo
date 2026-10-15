#!/usr/bin/env python3
"""
---
uid: d78cc16a
title: preflight — Tool
name: preflight
type: tool
status: active
owner: metis
domain: "Can this machine run the studio at all? Verifies the interpreter floor and every dependency declared in requirements.txt, using ONLY the standard library, and prints the exact remediation instead of an ImportError stack. Degrades to a known minimum on a studio forked before requirements.txt existed."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-preflight.py [--json] [--quiet]"
script_path: vault/tools/tropo-preflight.py
belt: true
belt_moment: boot and recover
belt_invocation: "python3 vault/tools/tropo-preflight.py"
belt_example: "python3 vault/tools/tropo-preflight.py --json"
trigger_description: "First command on any new machine, and the first thing to run when a tool dies on an import."
author: metis-g97
created: '2026-07-30'
created_by: metis-g97
schema_version: 2
governed_by: d5e1b4a3
member_of:
- 8dd772a0
---

tropo-preflight — can this machine run the studio at all?

WHY THIS EXISTS (metis-g97, 2026-07-30)
---------------------------------------
`requirements.txt` DECLARES the studio's Python dependencies (argus-a136,
2026-07-21, closing a root cause the v1.85.0-b4a genesis exposed). Nothing
VERIFIED them. That is the automatic-half/manual-half shape: the declaration is
machine-readable and the checking was left to an agent noticing an ImportError
stack mid-ceremony.

Two machines paid for it in one day:
  * Mike's new Mac — metis-g97's boot died on `yaml`, then on `cryptography`,
    one crash at a time, with no instruction attached to either.
  * The MindBridge work studio — forked from the v1.84.1 base (2026-07-10),
    which predates requirements.txt by eleven days. Val cannot read a
    declaration that studio never received, and the B4a update package does not
    ship it into the target.

So this tool has one hard constraint: **it must run when NOTHING is installed.**
Standard library only. No yaml. If it ever grows a third-party import it has
defeated its own purpose.

CORE READINESS IS NOT EVERY FUNCTION (f0159f2838d4, A179, 2026-09-12)
------------------------------------------------------------------
READY used to read "the governed toolchain can run" while every
Anthropic-backed tool died on import, because `anthropic` was declared
nowhere. The verdict is now scoped to what it checks: the interpreter floor and
the REQUIRED packages. Optional packages are declared in requirements.txt's
`# --- optional` block as data this tool reads, one line per function they
unlock, each with its install command. An absent optional package leaves core
READY and the exit code unchanged; its functions are listed as UNAVAILABLE with
that command, in both outputs. Presence is all this checks: an installed SDK
proves neither credentials nor that the provider is reachable, and no network
call or paid probe is made. `optional_unavailable_message()` is the same
reading for a SELECTED function, which must refuse before it runs.

USAGE
    python3 vault/tools/tropo-preflight.py            # human-readable
    python3 vault/tools/tropo-preflight.py --json     # machine-readable
    python3 vault/tools/tropo-preflight.py --quiet    # exit code only

EXIT CODES
    0  core ready (optional functions may still be unavailable; they never
       change the exit code)
    1  a required dependency or the interpreter floor is unmet
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import json
import os
import re
import sys
from pathlib import Path

# The interpreter floor the toolchain is written against. Declared in
# requirements.txt's header; restated here because preflight must work on a
# studio whose requirements.txt is missing entirely (the MindBridge case).
PYTHON_FLOOR = (3, 9)

# PyPI distribution name -> the module you actually import. These differ often
# enough that guessing is wrong: PyYAML imports as `yaml`.
IMPORT_NAME = {
    "pyyaml": "yaml",
    "cryptography": "cryptography",
    "anthropic": "anthropic",
    "pdfplumber": "pdfplumber",
    "mitmproxy": "mitmproxy",
    "markdown": "markdown",
}

# Fallback used ONLY when requirements.txt is absent — i.e. a studio forked
# before the declaration existed. Keeping this in sync is a maintenance cost we
# accept, because the alternative is telling a stranded studio nothing at all.
FALLBACK_REQUIRED = ["PyYAML", "cryptography"]


def studio_root() -> Path:
    """The studio root: this file lives at <root>/vault/tools/."""
    return Path(__file__).resolve().parents[2]


def parse_requirements(path: Path) -> tuple[list[str], bool]:
    """Return (required distribution names, file_found).

    Deliberately simple text parsing: a commented-out line is an OPTIONAL
    dependency by this file's own convention and must not be treated as
    required. Anything after a `#` on a live line is a trailing comment.
    """
    if not path.is_file():
        return (list(FALLBACK_REQUIRED), False)

    required: list[str] = []
    for raw in path.read_text(errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name = re.split(r"[<>=!~\[]", line, 1)[0].strip()
        if name:
            required.append(name)
    if not required:
        return (list(FALLBACK_REQUIRED), True)
    return (required, True)


def module_for(dist: str) -> str:
    return IMPORT_NAME.get(dist.lower(), dist.lower().replace("-", "_"))


# The optional block (f0159f2838d4). Everything after this marker is commented
# out, so pip and parse_requirements() skip it; only lines of the declared shape
#     # <package>  # needed by: <function> | install: <command>
# are read. Prose comments in the block never match: their first word is not
# followed by the `#` that opens the declaration.
OPTIONAL_MARKER = "# --- optional"
_OPTIONAL_LINE = re.compile(
    r"^#\s*(?P<dist>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:[<>=!~][^#]*)?"
    r"#\s*needed by:\s*(?P<function>.+?)\s*\|\s*install:\s*(?P<install>\S.*?)\s*$"
)


def parse_optional(path: Path) -> list[dict]:
    """Optional packages as requirements.txt declares them, in file order.

    Returns one dict per package: {"dist", "needed_by": [function, ...],
    "install"}. A package declared on several lines collects every function it
    unlocks; the first line's install command is the one reported. A missing
    file, or one with no optional block, declares nothing optional.
    """
    if not path.is_file():
        return []
    entries: dict[str, dict] = {}
    in_optional = False
    for raw in path.read_text(errors="ignore").splitlines():
        line = raw.strip()
        if line.startswith(OPTIONAL_MARKER):
            in_optional = True
            continue
        if not in_optional:
            continue
        match = _OPTIONAL_LINE.match(line)
        if not match:
            continue
        dist = match.group("dist")
        entry = entries.setdefault(
            dist.lower(),
            {"dist": dist, "needed_by": [], "install": match.group("install")},
        )
        function = match.group("function")
        if function not in entry["needed_by"]:
            entry["needed_by"].append(function)
    return list(entries.values())


def optional_report(path: Path) -> list[dict]:
    """Each declared optional package with its presence on this machine.

    Presence only, via the same `find_spec` check the core set gets. `installed`
    never means a credential exists or a provider answers.
    """
    rows = []
    for entry in parse_optional(path):
        mod = module_for(entry["dist"])
        installed, detail = check_module(mod)
        rows.append({
            "dist": entry["dist"],
            "module": mod,
            "installed": installed,
            "status": "installed" if installed else "unavailable",
            "detail": detail,
            "needed_by": list(entry["needed_by"]),
            "install": entry["install"],
        })
    return rows


def optional_unavailable_message(dist: str, function: str,
                                 root: Path | None = None) -> str | None:
    """What a SELECTED optional function says before it runs, or None.

    None means the package is present, and nothing more: not that a credential
    is set, and not that the provider is reachable. Otherwise the returned line
    names the package and the install command, both read from the declaration.
    A package the declaration does not name gets the plain pip command and is
    said to be undeclared, so the gap in the data stays visible.
    """
    installed, detail = check_module(module_for(dist))
    if installed:
        return None
    req_path = (root if root is not None else studio_root()) / "requirements.txt"
    entry = next(
        (e for e in parse_optional(req_path) if e["dist"].lower() == dist.lower()),
        None,
    )
    if entry is not None:
        install, undeclared = entry["install"], ""
    else:
        install = f"python3 -m pip install --user {dist}"
        undeclared = " (not declared in requirements.txt)"
    return (
        f"{function} is unavailable: it needs the optional package "
        f"'{dist}'{undeclared}, which is {detail} on this machine. "
        f"Install: {install}  -- nothing was attempted. Core Studio operation "
        f"does not need it; `python3 vault/tools/tropo-preflight.py` lists "
        f"every optional function."
    )


# Modules whose package can be found and yet die on import. `find_spec` proves a
# package is on disk, not that it works: the system `cryptography` 41.x on Debian
# and macOS images has a Rust binding that panics the moment its submodules load,
# while `import cryptography` alone succeeds. Metis G116 (2026-09-01) and G130
# (2026-09-10) both booted READY on such a box and watched the validator die on
# `cryptography.exceptions`. The probe below imports the submodule that actually
# breaks, in a subprocess, because a pyo3 panic is not a clean ImportError.
DEEP_PROBE = {
    "cryptography": "cryptography.exceptions",
}


def check_module(mod: str) -> tuple[bool, str]:
    """Importable AND working? Return (ok, detail). Never raises."""
    try:
        spec = importlib.util.find_spec(mod)
    except (ImportError, ValueError, ModuleNotFoundError, AttributeError):
        return (False, "not importable")
    if spec is None:
        return (False, "not installed")
    origin = spec.origin or "namespace"
    deep = DEEP_PROBE.get(mod)
    if deep:
        # Mirror the caller's site configuration: `python3 -s preflight` must
        # probe the same copy the caller would import (the negative control).
        cmd = [sys.executable] + (["-s"] if sys.flags.no_user_site else []) + ["-c", f"import {deep}"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except Exception as exc:  # the probe itself failing is not a verdict, and is said aloud
            return (True, f"{origin} (UNVERIFIED: deep probe could not run: {exc})")
        if proc.returncode != 0:
            last = (proc.stderr.strip().splitlines() or ["import failed"])[-1]
            return (False, f"BROKEN — installed at {origin} but `import {deep}` dies: {last}")
    return (True, origin)



def warn_from_caller(caller_name: str) -> None:
    """The first real caller surface (59c61b0e, folded into 00d776ae W1).

    tropo-validate.py and tropo-rebuild-index.py call this at their entry
    points, BEFORE their own work. WARN-SAFE per deb77758: a not-ready
    environment is one warn line naming the pip remedy, never a refusal —
    a broken dependency must never halt the studio's own repair tools.
    Covers the be9abd46 S8 class (shipped tools dead on import) at the
    earliest machine-local surface: the box's own tools now TELL the
    operator which dependency class is broken instead of failing opaque.
    Swallows everything: a preflight that cannot run must not block the
    caller either.
    """
    try:
        required, _found = parse_requirements(studio_root() / "requirements.txt")
        verdicts = {dist: check_module(module_for(dist)) for dist in required}
        missing = [d for d, (ok, _) in verdicts.items() if not ok]
        broken = [d for d in missing if verdicts[d][1].startswith("BROKEN")]
        py_ok = sys.version_info[:2] >= PYTHON_FLOOR
        if missing or not py_ok:
            what = ", ".join(missing) if missing else (
                f"python {'.'.join(map(str, PYTHON_FLOOR))}+ required"
            )
            remedy = (
                f"python3 -m pip install --user --upgrade {' '.join(broken)}"
                if broken else "pip3 install -r requirements.txt"
            )
            print(
                f"[PREFLIGHT] {caller_name}: environment not ready "
                f"({what}) — remedy: {remedy}. "
                f"Proceeding (warn-safe; 59c61b0e / be9abd46 S8 class).",
                file=sys.stderr,
            )
    except Exception as exc:  # never block the caller
        print(
            f"[PREFLIGHT] {caller_name}: check could not run ({exc}) — "
            f"proceeding.",
            file=sys.stderr,
        )


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True, description=__doc__)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--quiet", action="store_true", help="exit code only")
    args = ap.parse_args()

    root = studio_root()
    req_path = root / "requirements.txt"
    required, found = parse_requirements(req_path)

    py_ok = sys.version_info[:2] >= PYTHON_FLOOR
    py_actual = ".".join(str(p) for p in sys.version_info[:3])

    results = []
    missing = []
    for dist in required:
        mod = module_for(dist)
        ok, detail = check_module(mod)
        results.append({"dist": dist, "module": mod, "ok": ok, "detail": detail})
        if not ok:
            missing.append(dist)

    ready = py_ok and not missing

    # Optional functions are reported beside the core verdict, never inside it.
    optional = optional_report(req_path)
    unavailable_functions = [
        {"function": fn, "package": row["dist"], "install": row["install"]}
        for row in optional if not row["installed"]
        for fn in row["needed_by"]
    ]

    if args.json:
        print(json.dumps({
            # `ready` keeps its old key and exit-code meaning for every existing
            # reader; `core_ready` says the same thing under an honest name.
            "ready": ready,
            "core_ready": ready,
            "ready_scope": (
                "core Python dependencies: the interpreter floor and the "
                "required packages in requirements.txt. Optional functions "
                "are reported under `optional` and never change this verdict."
            ),
            "studio_root": str(root),
            "python": {"actual": py_actual, "floor": ".".join(map(str, PYTHON_FLOOR)), "ok": py_ok},
            "requirements_txt_found": found,
            "required": results,
            "missing": missing,
            "optional": optional,
            # False: requirements.txt is missing or declares no optional line,
            # so an empty `optional` means "not declared", not "all present".
            "optional_declared": bool(optional),
            "optional_unavailable": [r["dist"] for r in optional if not r["installed"]],
            "optional_functions_unavailable": unavailable_functions,
            "optional_note": (
                "An installed optional package proves neither credentials nor "
                "provider availability. Preflight checks presence only and "
                "makes no network call."
            ),
        }, indent=2))
        return 0 if ready else 1

    if args.quiet:
        return 0 if ready else 1

    print("Tropo preflight — can this machine run the studio?")
    print(f"  studio root : {root}")
    print(f"  python      : {py_actual}  ({'ok' if py_ok else 'BELOW FLOOR ' + '.'.join(map(str, PYTHON_FLOOR))})")
    if not found:
        print(f"  requirements: NOT FOUND at {req_path}")
        print("                This studio predates the dependency declaration")
        print("                (added 2026-07-21). Checking the known minimum instead.")
    else:
        print(f"  requirements: {req_path}")
    print()

    broken = [r["dist"] for r in results if not r["ok"] and r["detail"].startswith("BROKEN")]
    for r in results:
        mark = "ok  " if r["ok"] else ("BROKEN " if r["dist"] in broken else "MISSING")
        print(f"  [{mark}] {r['dist']}  (import {r['module']})")
        if r["dist"] in broken or "UNVERIFIED" in r["detail"]:
            print(f"           {r['detail']}")

    if optional:
        print()
        print("  Optional functions (declared in requirements.txt; NOT part of core readiness):")
        for r in optional:
            if r["installed"]:
                print(f"  [installed  ] {r['dist']}  (import {r['module']})"
                      f" — package present; credentials and provider reachability not checked")
                for fn in r["needed_by"]:
                    print(f"                 enables    : {fn}")
            else:
                print(f"  [UNAVAILABLE] {r['dist']}  (import {r['module']}) — {r['detail']}")
                for fn in r["needed_by"]:
                    print(f"                 unavailable: {fn}")
                print(f"                 install    : {r['install']}")
    else:
        # Silence here would read as "nothing optional is missing". Say that
        # nothing was declared, so nothing could be listed (f0159f2838d4 review).
        print()
        print("  Optional functions: none declared (requirements.txt is missing, or it")
        print("  predates the declared optional lines), so none can be listed here. A")
        print("  selected function that needs a missing package still says so first.")

    print()
    if ready:
        print("READY — Core Python dependencies ready.")
        if unavailable_functions:
            print(f"  {len(unavailable_functions)} optional function(s) unavailable on this "
                  f"machine (listed above, each with its install command).")
            # Boot surfaces say "apply the cure preflight names": an optional
            # package is a cure only for someone who wants its function.
            print("  Core Studio operation does not need them: install one only to use a "
                  "function it enables.")
        return 0

    print("NOT READY. Fix, in order:")
    step = 1
    if not py_ok:
        print(f"  {step}. Python {'.'.join(map(str, PYTHON_FLOOR))}+ is required; this is {py_actual}.")
        print("     On macOS, the stock interpreter comes with the command line tools:")
        print("         xcode-select --install")
        step += 1
    if broken:
        print(f"  {step}. Replace the broken package(s) — a plain install is a no-op because the")
        print("     broken copy already satisfies the requirement; upgrade over it:")
        print(f"         python3 -m pip install --user --upgrade {' '.join(broken)}")
        step += 1
    missing = [d for d in missing if d not in broken]
    if missing:
        print(f"  {step}. Install the missing packages (no sudo, no virtualenv needed):")
        if found:
            print(f"         python3 -m pip install --user -r {req_path}")
        else:
            print(f"         python3 -m pip install --user {' '.join(missing)}")
        print()
        print("     NOTE: if you are following a B4a update package, its own")
        print("     requirements.txt declares cryptography ONLY. The studio also")
        print("     needs PyYAML — 53 modules import it. Install both.")
        step += 1
    print()
    print("  Then re-run: python3 vault/tools/tropo-preflight.py")
    return 1


if __name__ == "__main__":
    try:
        try:
            from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
        except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
            tool_run = None
        if tool_run:
            tool_run.run(main, __file__)
        else:
            sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
