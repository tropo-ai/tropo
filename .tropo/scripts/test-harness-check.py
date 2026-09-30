#!/usr/bin/env python3
"""test-harness-check.py — the mechanical-regression layer of the Release Test-Harness.

Design-brief f13cc214 (Mike-A115). Deterministic, zero-judgment PASS/FAIL checks a cold agent
(or a human) runs against a release build to answer "does this release still work?" — the
automated-regression half. The guided stranger-walk (agent judgment) is the playbook's other half.

SELF-CONTAINED BY DESIGN: no studio imports, stdlib only — it must run inside a stranger's
downloaded release with nothing but Python. Run it from the release root, or pass --release-dir.
Two checks read the RELEASE's own code, never a studio's: 6 loads the box's fenced frontmatter
reader (vault/tools/lib/governed_path.py) by path, and 6b runs the box's path validator; a box
missing either fails that check as "cannot verify".
Writes a machine + human readable verdict; exit 0 = all PASS, nonzero = at least one FAIL.

PROTOTYPE (Argus A115, 2026-06-17) — lock-ready for the v1.72 cycle, which wires it into
Build-Release Phase 3 + the canonical playbook. Golden-output snapshots (diff actual-vs-expected
per release) are the planned v1.1 hardening; this v0 checks structural + integrity invariants.
"""
import sys, os, json, re, argparse, ast, subprocess
from pathlib import Path

# Files/dirs every Tropo release must contain for a stranger to cold-boot.
# H1 (258f5aa6): CLAUDE.md + .tropo/concierge/activate.md added per gate-4 gauntlet finding.
REQUIRED = [
    "AGENTS.md", "README.md", "START-TROPO.md", "CAPSULE.md", "CLAUDE.md",
    ".tropo/version.md", ".tropo/orientation.md", ".tropo/playbooks",
    ".tropo/concierge/activate.md",
    # vault/00-index.jsonl removed from required set 2026-08-15 (metis-g108, Mike standing auth):
    # the box ships INDEX-FREE by ruled design since v1.87 (talos-t41 d677d73d "ship no SQLite",
    # evt 113) — Step 10.2 purges all derived index surfaces for digest determinism; the customer's
    # first boot derives them via the shipped rebuilder. The rebuilder shipping is checked below.
    "vault/tools/tropo-rebuild-vault.py",
]
#: Must NEVER ship from vault/files. `argo-reference` is the live spelling of reference-only
#: (2,610 records in Argo's vault/files on 2026-09-28; `reference-only` itself is carried by
#: none and is not in tropo-validate's enum). The build ships a vault/files record only when
#: its scope is `ship` (test_release_harness_preflight_v186: "release extraction must remain a
#: positive ship-scope filter"), and v1.101.0 shipped 251 of 251 `ship`, so a reference record
#: in a box is a leak (f0156dcd2699, from sa.skeptic 224).
PRIVATE_SCOPES = ("argo-private", "argo-reference", "reference-only")

#: Every top-level line inside a CLOSED frontmatter block that a YAML reader takes as the
#: `extraction_scope` key (column 0; bare or quoted; any spacing before the colon), with its raw
#: value. Never matched against a character window (f0156dcd2699: 46 of Argo's 733 private
#: records end theirs past the 1,500 characters check 6 read).
_SCOPE_KEY = re.compile(r"""^(['"]?)extraction_scope\1[ \t]*:(.*)$""", re.M)
#: The one value shape check 6 reads: a single word, bare or quoted. Anything else a YAML reader
#: accepts (a tag, an anchor, a value on the next line, a flow or block scalar) is unreadable
#: HERE, so it fails the check instead of reading as "not private". All 4,107 scope lines in
#: Argo's vault/files on 2026-09-28 are one bare word.
_SCOPE_WORD = re.compile(r"""^(['"]?)([A-Za-z0-9_-]+)\1$""")


def _continues(block: str, end: int) -> bool:
    """Whether the value of the key line ending at `end` goes on: YAML folds a following
    indented line (blank lines between allowed, comment lines not) into a plain scalar, so
    `extraction_scope: ship` above `  argo-private` states `ship argo-private`."""
    for line in block[end:].split("\n")[1:]:
        if line.strip():
            return bool(re.match(r"[ \t]+[^ \t#]", line))
    return False


def _scope_values(block: str):
    """(words, unread) for every top-level extraction_scope key in a closed block: the single
    words, and the raw values that are not one. A value continued on an indented next line is
    not one word, whatever its first line says (f0156dcd2699 What to Do 9)."""
    words, unread = [], []
    # A merge key can carry the scope from another mapping (`<<: *a`), and this check does not
    # follow merges, so a block with one is not clean (argus-a203's round 2, R2-6).
    if _MERGE_KEY.search(block):
        unread.append("<< (a YAML merge key, which this check does not follow)")
    for m in _SCOPE_KEY.finditer(block):
        if _continues(block, m.end()):
            unread.append(f"{m.group(2).strip()} (continued on an indented next line)")
            continue
        value = re.sub(r"[ \t]+#.*$", "", m.group(2)).strip()
        word = _SCOPE_WORD.match(value)
        if word:
            words.append(word.group(2))
        else:
            unread.append(m.group(2).strip())
    return words, unread


#: The two records genesis writes into a BOOTED Studio's vault/files with no extraction_scope,
#: by design (vault/tools/tropo-rebuild-index.py `_mint_genesis_pair`: "that absence is the
#: whole point"). A box never carries them, since every in-box rebuild runs --no-genesis, but
#: the playbook says a downloader can always run L1, and after first boot the allowlist read
#: both as NOT-SHIP (the callers lens on f0156dcd2699). Matched by the whole shape genesis
#: writes, and only when the record states no scope at all.
_GENESIS_SHAPES = (
    {"created_by": "genesis-bootstrap", "type": "project", "slug": "01-studio-inbox"},
    {"created_by": "genesis-bootstrap", "type": "entity", "subtype": "vault-entity"},
)
_TOP_LEVEL_FIELD = re.compile(r"^([a-z_]+):[ \t]*(\S.*?)[ \t]*$", re.M)


def _genesis_record(block: str) -> bool:
    fields = dict(_TOP_LEVEL_FIELD.findall(block))
    return any(all(fields.get(key) == value for key, value in shape.items())
               for shape in _GENESIS_SHAPES)


_PRIVATE_WORD = re.compile(r"(?<![\w-])argo-private(?![\w-])")
_MERGE_KEY = re.compile(r"^<<[ \t]*:", re.M)
_BOM = chr(0xFEFF)   # a byte-order mark, spelled out: no invisible character in this source
#: Where a governed record lives outside vault/files: markdown, and a tool's module docstring,
#: where every vault/tools/*.py keeps its frontmatter (argus-a203's round 2, R2-2).
_SWEPT_SUFFIXES = (".md", ".markdown", ".py")


def _loose_block(text: str):
    """A frontmatter block read loosely, for the sweep outside vault/files: a byte-order mark
    before the opening fence and blanks after either fence do not hide a record (argus-a203's
    round 2, R2-4). None when the first line is not a fence, which is not a record. A block
    that opens and never closes is read whole, so a private line in a truncated record counts."""
    lines = text.lstrip(_BOM).split("\n")
    if lines[0].rstrip() != "---":
        return None
    for end, line in enumerate(lines[1:], 1):
        if line.rstrip() == "---":
            return "\n".join(lines[1:end])
    return "\n".join(lines[1:])


def _tool_block(text: str, tool_reader):
    """(a tool's frontmatter block or None, why unreadable or None), through the box's one
    reader, lib/python_tool_frontmatter (R2-2; lens A of the round-2 re-gate: a parser that
    needed the quotes alone on line 1 read 105 of the box's 114). A byte-order mark is stripped
    first (R2-4). A module docstring whose first line is a fence but which yields no block
    opened frontmatter and never closed it: unreadable, never "not a record"."""
    text = text.lstrip(_BOM)
    block = tool_reader.tool_frontmatter(text)
    if block is not None:
        return block, None
    doc = tool_reader.module_docstring(text)
    if doc is not None and doc.lstrip().split("\n", 1)[0].rstrip() == "---":
        return None, "frontmatter opens in the module docstring and never closes"
    return None, None


def private_scope_sweep(root: Path, reader, tool_reader=None) -> dict:
    """Every governed record in the box OUTSIDE the vault/files entries the allowlist reads,
    recursive, and which of them is argo-private: {"private": [(path, scope)], "unreadable":
    [(path, why)], "examined": N} (f0156dcd2699 What to Do 6).

    The allowlist reads only `vault/files/*.md`, and v1.101.0 shipped two argo-private
    records from `vault/tools/tests/fixtures/`, where the build copies wholesale. Outside
    vault/files a record may ship at any scope but argo-private (argo-reference there marks
    reference use), so only argo-private fails here, by path, with a scope value this check
    cannot read, which may be argo-private in a shape it does not parse. A file with no frontmatter is
    not a governed record; a block that opens and never closes is read whole, so a private
    line inside a truncated record still counts; a block still open at the reader's ceiling
    is unreadable, as above. A tool's frontmatter is read through the box's own
    lib/python_tool_frontmatter, loaded by path when not given; a box without a usable one
    reads every tool as unreadable, never clean."""
    sweep = {"private": [], "unreadable": [], "examined": 0}
    allowlisted = root / "vault" / "files"
    ceiling = getattr(reader, "FRONTMATTER_CEILING", 1 << 20)
    tool_unusable = ""
    if tool_reader is None:
        tool_reader, tool_unusable = _box_tool_reader(root)
    for path in sorted(root.rglob("*")):
        suffix = path.suffix.lower()
        if suffix not in _SWEPT_SUFFIXES or not path.is_file():
            continue
        if path.parent == allowlisted and path.suffix == ".md":
            continue
        rel = path.relative_to(root).as_posix()
        text = None
        if suffix == ".py":
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                sweep["unreadable"].append((rel, f"cannot be read ({type(exc).__name__})"))
                continue
            if tool_reader is None:
                if "---" in source:
                    sweep["examined"] += 1
                    sweep["unreadable"].append(
                        (rel, f"the box's tool frontmatter reader is {tool_unusable}"))
                continue
            text, why = _tool_block(source, tool_reader)
            if text is None:
                if why:
                    sweep["examined"] += 1
                    sweep["unreadable"].append((rel, why))
                continue
        else:
            try:
                text = reader.frontmatter_text(path)
            except reader.FrontmatterTooLong:
                sweep["examined"] += 1
                sweep["unreadable"].append((rel, "frontmatter still open at the reader's ceiling"))
                continue
        if text is None:
            try:
                with path.open("rb") as handle:
                    head = handle.read(ceiling).decode("utf-8", errors="replace")
            except OSError as exc:
                sweep["unreadable"].append((rel, f"cannot be read ({exc.__class__.__name__})"))
                continue
            text = _loose_block(head)   # a tool never reaches here: its reader is above
            if text is None:
                continue
        sweep["examined"] += 1
        stated, unread = _scope_values(text)
        if "argo-private" in stated or any(_PRIVATE_WORD.search(raw) for raw in unread):
            sweep["private"].append((rel, "argo-private"))
        # A value this check cannot read may say argo-private on its next line or through an
        # alias (`ship` over `  argo-private`; `*a`; `>`), so it fails here as it does in
        # vault/files: unreadable, never clean (sa.skeptic 225).
        elif unread:  # continued, aliased or folded
            sweep["unreadable"].append(
                (rel, f"an extraction_scope value that is not one word ({unread[0][:40]!r})"))
    return sweep


def _check(name, ok, detail=""):
    return {"check": name, "ok": bool(ok), "detail": detail}


def _box_fenced_reader(root: Path):
    """(the box's own fenced frontmatter reader, or None; why it is not usable).

    `lib/governed_path.frontmatter_text` (f0151743324e) reads a block to its closing fence
    under a ceiling and raises a named error past it. It imports only the standard library
    (test_harness_check_scope_f0156dcd2699 pins that it loads with nothing else), so it is
    loaded BY PATH from the box, the way check 6b runs the box's own validator: this
    checker still imports nothing from a studio, and the rule is read in one place. A box
    whose reader is absent, fails to load, or predates the fence cannot be checked, and
    check 6 says WHICH of the three. Loading it writes no bytecode, so check 6 leaves
    nothing in the box it judges."""
    import importlib.util
    path = root / "vault" / "tools" / "lib" / "governed_path.py"
    if not path.is_file():
        return None, "absent"
    name = f"_test_harness_box_governed_path_{abs(hash(str(path)))}"
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - a reader that cannot load cannot vouch for a box
        sys.modules.pop(name, None)
        return None, f"present and failed to load ({type(exc).__name__}: {exc})"[:300]
    finally:
        sys.dont_write_bytecode = previous
    named = getattr(module, "FrontmatterTooLong", None)
    fenced = (callable(getattr(module, "frontmatter_text", None))
              and isinstance(named, type) and issubclass(named, Exception))
    if not fenced:
        return None, ("present and loads, but predates the fenced reader (no frontmatter_text "
                      "raising FrontmatterTooLong)")
    return module, ""


def _box_tool_reader(root: Path):
    """(the box's own lib/python_tool_frontmatter, or None; why it is not usable).

    The one reader of a tool's docstring frontmatter, every fence shape, through the AST's
    module docstring. Standard library only, so it is loaded BY PATH from the box as the
    fenced reader is, writing no bytecode (lens A of the round-2 re-gate)."""
    import importlib.util
    path = root / "vault" / "tools" / "lib" / "python_tool_frontmatter.py"
    if not path.is_file():
        return None, "absent"
    name = f"_test_harness_box_tool_frontmatter_{abs(hash(str(path)))}"
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True   # nor for the tool reader: check 6 leaves the box as found
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - a reader that cannot load cannot vouch for a box
        sys.modules.pop(name, None)
        return None, f"present and failed to load ({exc.__class__.__name__}: {exc})"[:300]
    finally:
        sys.dont_write_bytecode = previous
    if not (callable(getattr(module, "tool_frontmatter", None))
            and callable(getattr(module, "module_docstring", None))):
        return None, "present and loads, but has no tool_frontmatter and module_docstring"
    return module, ""


def private_scope_census(vfiles: Path, reader) -> dict:
    """Every `vault/files/*.md` entry's own `extraction_scope`, read from its CLOSED
    frontmatter through the fenced reader: {"private": [(name, scope)], "not_ship":
    [(name, what)], "unreadable": [(name, why)], "examined": N}. Clean means every entry
    states exactly `ship`.

    An entry there is a governed record, so one whose scope cannot be read is unreadable,
    never clean: a file that cannot be opened, a frontmatter still open at the reader's
    ceiling, one the reader finds no closed block in (unterminated, absent, or behind a
    byte-order mark), and a scope value that is not one word. Reading "no block" as "no
    scope" would pass the very record a build reader that stumbled on the same file let
    through. On 2026-09-28 every one of Argo's 6,220 entries opens with a fence the reader
    closes."""
    census = {"private": [], "not_ship": [], "unreadable": [], "genesis": [], "examined": 0}
    if not vfiles.is_dir():
        return census
    for p in sorted(vfiles.glob("*.md")):
        census["examined"] += 1
        try:
            block = reader.frontmatter_text(p)
        except reader.FrontmatterTooLong:
            census["unreadable"].append((p.name, "frontmatter still open at the reader's ceiling"))
            continue
        if block is None:
            try:
                with p.open("rb") as handle:
                    handle.read(1)
            except OSError as exc:
                census["unreadable"].append((p.name, f"cannot be read ({exc.__class__.__name__})"))
                continue
            census["unreadable"].append((p.name, "no closed frontmatter block"))
            continue
        # Every top-level scope key, not the first: a YAML reader keeps the LAST of two, so
        # a block that says `ship` and then `argo-private` is private.
        words, unread = _scope_values(block)
        # A private word inside a value this check cannot read (`!!str argo-private`) is
        # still named a leak, not only unreadable.
        private = [word for word in words if word in PRIVATE_SCOPES] + [
            scope for raw in unread for scope in PRIVATE_SCOPES
            if re.search(rf"(?<![\w-]){re.escape(scope)}(?![\w-])", raw)]
        if private:
            census["private"].append((p.name, private[0]))
        elif unread:
            census["unreadable"].append((p.name, f"an extraction_scope value that is not one word "
                                                 f"({unread[0][:40]!r})"))
        # THE ALLOWLIST (argus-a202's ruling, evt 1760): the build ships a vault/files entry
        # only at scope `ship`, so the checker reads that fact the same way. An entry that
        # states no scope (the index backfills it as argo-reference: 2,113 in Argo on
        # 2026-09-28), or any word but `ship` (a spelling not yet invented included), is
        # NOT-SHIP; a recognised private scope keeps its own name above, LEAKED.
        elif not words and _genesis_record(block):
            census["genesis"].append(p.name)
        elif not words:
            census["not_ship"].append((p.name, "states no extraction_scope"))
        elif any(word != "ship" for word in words):
            census["not_ship"].append(
                (p.name, "extraction_scope " + "/".join(w for w in words if w != "ship")))
    return census


def _lib_import_closure(root: Path):
    """Return missing/syntax findings for shipped tools' transitive lib imports."""
    module_files = {}
    for lib_root in (root / "vault/tools/lib", root / ".tropo/scripts/lib"):
        if not lib_root.is_dir():
            continue
        for path in lib_root.rglob("*.py"):
            relative = path.relative_to(lib_root)
            suffix = relative.parent.parts if path.name == "__init__.py" else relative.with_suffix("").parts
            module = ".".join(("lib", *suffix))
            module_files.setdefault(module, []).append((path, module, path.name == "__init__.py"))

    tools_dir = root / "vault/tools"
    starts = [(path, "", False) for path in sorted(tools_dir.glob("*.py"))] if tools_dir.is_dir() else []
    queue = list(starts)
    seen = set()
    missing = set()
    syntax_errors = set()
    resolved_libs = set()

    while queue:
        path, current_module, is_package = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            syntax_errors.add(f"{path.relative_to(root)}: {exc}")
            continue

        required = set()
        current_package = current_module if is_package else current_module.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                required.update(alias.name for alias in node.names if alias.name.startswith("lib."))
            elif isinstance(node, ast.ImportFrom):
                if node.level and current_module.startswith("lib"):
                    package_parts = current_package.split(".")
                    trim = node.level - 1
                    if trim >= len(package_parts):
                        continue
                    base_parts = package_parts[:len(package_parts) - trim]
                    if node.module:
                        required.add(".".join((*base_parts, *node.module.split("."))))
                    else:
                        required.update(".".join((*base_parts, alias.name))
                                        for alias in node.names if alias.name != "*")
                elif node.module == "lib":
                    required.update(f"lib.{alias.name}" for alias in node.names if alias.name != "*")
                elif node.module and node.module.startswith("lib."):
                    required.add(node.module)

        for module in sorted(required):
            candidates = module_files.get(module)
            if not candidates:
                missing.add(f"{path.relative_to(root)} -> {module}")
                continue
            resolved_libs.add(module)
            queue.extend(candidates)

    return starts, resolved_libs, sorted(missing), sorted(syntax_errors)


def run_checks(root: Path):
    results = []

    # 1. Required structure
    missing = [f for f in REQUIRED if not (root / f).exists()]
    results.append(_check("required files/dirs present", not missing,
                          "all present" if not missing else f"MISSING: {missing}"))

    # 2. Index integrity — every line valid JSON with uid+type
    idx = root / "vault" / "00-index.jsonl"
    rows, bad = 0, 0
    uids = set()
    if idx.is_file():
        for line in idx.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            rows += 1
            try:
                d = json.loads(line)
                if not d.get("uid") or not d.get("type"):
                    bad += 1
                else:
                    uids.add(d["uid"])
            except Exception:
                bad += 1
        # (E) v0.1 fix: rows>0 guard — empty file gives rows=0,bad=0 which was PASS before
        ok = bad == 0 and rows > 0
        results.append(_check("index parses (every row valid JSON + uid/type)", ok,
                              f"{rows} rows, {bad} malformed" if rows > 0 else "EMPTY — index has 0 rows"))
    else:
        # Index-free box is the ruled design (t41 d677d73d): derived on first boot by the
        # shipped rebuilder, whose presence is asserted in the required-files check above.
        results.append(_check("index parses", True,
                              "not shipped (derive-on-first-boot design, v1.87+); rebuilder ships"))

    # 3. Version stamped — accept either bare "v1.71.0" or frontmatter `version: "1.71.0"`
    # (the build stamps version.md as a formatted markdown doc; source is bare — handle both)
    vf = root / ".tropo" / "version.md"
    raw = vf.read_text() if vf.is_file() else ""
    ver = ""
    m = re.search(r'(?m)^\s*version:\s*["\']?v?(\d+\.\d+\.\d+)', raw)
    if m:
        ver = "v" + m.group(1)
    else:
        m2 = re.search(r'v?(\d+\.\d+\.\d+)', raw)
        if m2:
            ver = "v" + m2.group(1)
    # (F) v0.1 fix: value floor — v0.0.0 matches the shape regex but is not a real release version
    ver_ok = bool(ver) and ver != "v0.0.0"
    results.append(_check("version stamped", ver_ok, f"version = {ver or '(unparseable)'}"))

    # 4. Capsules present — the type system ships (v1.60+ path: vault/files/ as type:capsule-definition)
    # Pre-v1.60: capsules lived at .tropo/capsules/*.capsule.md (kernel copy).
    # Post-v1.60 migration: capsules are vault entries (extraction_scope:ship) landing in vault/files/<uid>.md.
    vfiles_dir = root / "vault" / "files"
    caps = []
    if vfiles_dir.is_dir():
        for p in vfiles_dir.glob("*.md"):
            if p.stat().st_size == 0:
                continue
            head = p.read_bytes()[:500].decode("utf-8", errors="replace")
            if "type: capsule-definition" in head:
                caps.append(p)
    results.append(_check("capsule definitions ship", len(caps) > 0,
                          f"{len(caps)} capsule-definition entries in vault/files"))

    # 5. Manifest present
    results.append(_check("MANIFEST present", (root / "MANIFEST.md").is_file(),
                          "MANIFEST.md" if (root / "MANIFEST.md").is_file() else "absent (non-fatal warn upstream)"))

    # 6. Only ship-scoped entries in vault/files (f0156dcd2699; the name is kept, it is the
    # id every caller keys on). Each entry's scope is read from its closed frontmatter
    # through the box's own fenced reader: the 1,500-character window this read before could
    # not fail for 46 of the 733 private-scope records in Argo's vault/files on 2026-09-28,
    # and a single-quoted scope never matched. And it is an ALLOWLIST, argus-a202's ruling
    # (evt 1760): the build ships an entry only at scope `ship`, so a denylist checker beside
    # an allowlist builder would be two readers of one fact. It refuses the release: its
    # irreversible harm is private content published to the public (deb77758).
    vfiles = root / "vault" / "files"
    reader, unusable = _box_fenced_reader(root)
    tool_reader, tool_unusable = _box_tool_reader(root)
    if reader is None:
        results.append(_check(
            "no private/reference-only scope leaked into vault/files", False,
            f"the box's frontmatter reader (vault/tools/lib/governed_path.py) is {unusable} "
            f"— cannot verify; treat as fail"))
    elif tool_reader is None:
        results.append(_check(
            "no private/reference-only scope leaked into vault/files",
            False,
            f"the box's tool frontmatter reader (vault/tools/lib/python_tool_frontmatter.py) is "
            f"{tool_unusable} — cannot verify; treat as fail"))
    else:
        # The same check reaches the whole box (f0156dcd2699 What to Do 6): the allowlist
        # over vault/files, and argo-private by path anywhere else a governed record sits.
        census = private_scope_census(vfiles, reader)
        sweep = private_scope_sweep(root, reader)
        leaks = ([name for name, _scope in census["private"]]
                 + [path for path, _scope in sweep["private"]])
        not_ship = [f"{name} ({what})" for name, what in census["not_ship"]]
        unreadable = ([f"{name} ({why})" for name, why in census["unreadable"]]
                      + [f"{path} ({why})" for path, why in sweep["unreadable"]])
        problems = []
        if leaks:
            problems.append(f"LEAKED: {leaks[:5]}{'…' if len(leaks) > 5 else ''}")
        if not_ship:
            problems.append(f"NOT-SHIP: {not_ship[:5]}{'…' if len(not_ship) > 5 else ''}")
        if unreadable:
            problems.append(f"UNREADABLE, not clean: {unreadable[:5]}{'…' if len(unreadable) > 5 else ''}")
        genesis = (f"; {len(census['genesis'])} genesis record(s) of a booted Studio, which "
                   f"state no scope by design" if census["genesis"] else "")
        results.append(_check(
            "no private/reference-only scope leaked into vault/files", not problems,
            f"clean ({census['examined']} entries, each read to its closing fence; "
            f"{sweep['examined']} governed records elsewhere in the box, none argo-private"
            f"{genesis})" if not problems
            else "; ".join(problems)))

    # 6b. No maintainer machine paths anywhere in the box (v1.90.0, metis-g110).
    #
    # Check 6 above was named "no private/reference-only content leaked" and was
    # read by everyone, me included, as meaning what it says. It scans exactly
    # one directory (vault/files), only .md files, only the first 1500 bytes
    # (to the closing fence since f0156dcd2699), only for an extraction_scope
    # frontmatter tag. v1.90.0 shipped three of my
    # own release-execution shell scripts in vault/updates/ — hardcoded to
    # the maintainer's own studio root (<vault-root>), one of them carrying a note
    # that the build had passed a gate only by bypass — into the directory README
    # tells the customer is theirs. Check 6 passed. It could not have failed:
    # nothing it looks at could contain a .sh file.
    #
    # The instrument that catches this already existed and nothing called it:
    # vault/tools/tropo-validate-no-absolute-paths.py (c9b7d4e2, owner argus),
    # domain "fails if any committed file contains absolute machine paths".
    # Zero call sites outside its own unit test. This is the call site.
    #
    # It refuses rather than warns, and it earns that: publishing a maintainer's
    # filesystem layout and internal deliberation to a public repository cannot
    # be taken back (deb77758). Legitimate examples use the marker the validator
    # already documents: `<!-- portability:exempt -->`.
    abs_tool = root / "vault" / "tools" / "tropo-validate-no-absolute-paths.py"
    if not abs_tool.is_file():
        results.append(_check("no maintainer machine paths in the box", False,
                              "validator ABSENT from the package — cannot verify; treat as fail"))
    else:
        try:
            _ap = subprocess.run([sys.executable, str(abs_tool), str(root)],
                                 capture_output=True, text=True, timeout=180)
            # Count the validator's own hit lines ("    L<n>  [<pattern>]  <excerpt>"),
            # never one path shape: keyed on "/Users/", a FAIL made only of
            # home-anchored hits reported "0 hit(s)" (v1.101 step_10_9, f015e6c8c9f0).
            _hits = [ln for ln in (_ap.stdout or "").splitlines()
                     if re.match(r"\s+L\d+\s+\[", ln)]
            # The detail string lands in test-report.md, which ships. Echoing a
            # hit verbatim would reprint the very path we are refusing to ship,
            # and would make this check permanently unclean by its own output.
            # Count and file names only; the operator reads the validator itself.
            results.append(_check(
                "no maintainer machine paths in the box", _ap.returncode == 0,
                "clean" if _ap.returncode == 0
                else (f"{len(_hits)} absolute-path hit(s) — run "
                      f"vault/tools/tropo-validate-no-absolute-paths.py on the box for the list")))
        except Exception as exc:  # noqa: BLE001 - a check that cannot run is not a pass
            results.append(_check("no maintainer machine paths in the box", False,
                                  f"validator could not run: {exc}"))

    # 7. (G) v0.1 fix: .tropo/playbooks/*.md count>0 — dir-exists was PASS even with 0 playbooks
    playbooks_dir = root / ".tropo" / "playbooks"
    playbooks = list(playbooks_dir.glob("*.md")) if playbooks_dir.is_dir() else []
    results.append(_check(".tropo/playbooks has at least one .md playbook", len(playbooks) > 0,
                          f"{len(playbooks)} playbooks" if playbooks else "EMPTY — no .md files in .tropo/playbooks/"))

    # 8. H2 (258f5aa6) — START-TROPO.md is non-empty (has ≥ 1 non-blank line)
    st = root / "START-TROPO.md"
    st_lines = [ln for ln in st.read_text().splitlines() if ln.strip()] if st.is_file() else []
    results.append(_check("START-TROPO.md non-empty", len(st_lines) > 0,
                          f"{len(st_lines)} non-blank lines" if st_lines else "empty or absent"))

    # 8. H3 (258f5aa6) + (H3) v0.1 fix: size>0 — a 0-byte validator placeholder was presence-PASS before
    validator = root / "vault" / "tools" / "tropo-validate.py"
    val_ok = validator.is_file() and validator.stat().st_size > 0
    val_detail = (f"present ({validator.stat().st_size} bytes)" if val_ok
                  else ("ABSENT" if not validator.is_file() else "EMPTY (0 bytes) — not a real validator"))
    results.append(_check("tropo-validate.py present and non-empty", val_ok, val_detail))

    # 9. Shipped tool closure — every static lib import must resolve inside the package,
    # including imports made by imported lib modules.
    tools, resolved_libs, missing_libs, syntax_errors = _lib_import_closure(root)
    import_findings = syntax_errors + missing_libs
    import_detail = (
        f"{len(tools)} tools, {len(resolved_libs)} lib modules resolved"
        if not import_findings else
        f"BROKEN: {import_findings[:5]}{'…' if len(import_findings) > 5 else ''}"
    )
    results.append(_check("shipped Python lib import closure", not import_findings, import_detail))

    # 10. H4 (258f5aa6) — golden-output snapshot (compare if expected-checks.json exists, else skip)
    snapshot_f = root / "expected-checks.json"
    if snapshot_f.is_file():
        try:
            expected = json.loads(snapshot_f.read_text())
            actual_names = [r["check"] for r in results]
            missing = [n for n in expected if n not in actual_names]
            extra = [n for n in actual_names if n not in expected]
            ok = not missing and not extra
            detail = "matches snapshot" if ok else f"missing={missing[:3]} extra={extra[:3]}"
            results.append(_check("golden-output snapshot match", ok, detail))
        except Exception as e:
            results.append(_check("golden-output snapshot match", False, f"snapshot parse error: {e}"))
    else:
        results.append(_check("golden-output snapshot (not seeded — skip)", True,
                              "no expected-checks.json; seed with check names to activate"))

    return results, {"index_rows": rows, "uids": len(uids), "version": ver, "capsule_defs": len(caps)}


def write_report(root: Path, results, stats, mode="mechanical"):
    passed = sum(1 for r in results if r["ok"])
    total = len(results)
    verdict = "PASS" if passed == total else "FAIL"
    lines = [
        f"# Release Test-Report — mechanical layer ({verdict})",
        "",
        # NEVER the absolute path. This report is written INTO the directory it
        # describes and ships inside the box, so an absolute release_dir here put
        # the build machine's filesystem layout in every customer's package — and,
        # once check 6b existed, poisoned the very scan that looks for it: the
        # report is written into the scanned tree, so the check could never come
        # back clean once a report existed. Self-poisoning found by sa.cold-boot,
        # v1.90.0. The basename is all a reader needs. metis-g110, 2026-08-22.
        f"- release_dir: `{root.name}` (basename only — this file ships)",
        f"- mode: {mode} (deterministic regression; the guided stranger-walk is the playbook's other half)",
        f"- result: **{passed}/{total} checks passed**",
        f"- stats: {stats}",
        "",
        "| Check | Verdict | Detail |",
        "|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r['check']} | {'✓ PASS' if r['ok'] else '✗ FAIL'} | {r['detail']} |")
    lines.append("")
    report = root / "test-report.md"
    report.write_text("\n".join(lines) + "\n")
    return report, verdict, passed, total


def main(argv=None):
    ap = argparse.ArgumentParser(description="Release Test-Harness — mechanical regression checks")
    ap.add_argument("--release-dir", default=".", help="release build root (default: cwd)")
    ap.add_argument("--no-report", action="store_true", help="print only; don't write test-report.md")
    args = ap.parse_args(argv)
    root = Path(args.release_dir).resolve()
    results, stats = run_checks(root)
    for r in results:
        print(f"  {'✓' if r['ok'] else '✗ FAIL'}  {r['check']} — {r['detail']}")
    passed = sum(1 for r in results if r["ok"])
    print(f"\n{passed}/{len(results)} mechanical checks passed")
    if not args.no_report:
        report, verdict, p, t = write_report(root, results, stats)
        print(f"report → {report} ({verdict} {p}/{t})")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
