#!/usr/bin/env python3
"""Apply the classified S5 UID-guidance amendment (f0152efa4cd6).

No arguments means a dry run. The fixture is a reviewed, fixed-commit edit
plan, not an exception list grown by this scanner. Historical/protected text
is read from that commit; registry regeneration never establishes preservation.
"""
from __future__ import annotations

import argparse
import difflib
import functools
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "vault/tools"))
import yaml
from lib.governed_path import UID_SHAPES

MANIFEST = "vault/tools/tests/fixtures/uid-rule-sweep.json"
SCHEMA = ".tropo/schema/group-authority-v1.schema.json"
ORIGINAL = re.compile(r"8-hex|8hex|8-char|\[0-9a-f\]\{8\}")
EXPANDED = re.compile(
    ORIGINAL.pattern
    + r"|\b(?:eight|8)[ -]*(?:char(?:acter)?s?|(?:random\s+)?(?:lowercase\s+)?hex)"
    + r"|openssl\s+rand\s+-hex\s+4\b|secrets\.token_hex\(\s*4\s*\)"
    + r"|uuid4.{0,100}\[\s*(?:0\s*)?:\s*8\s*\]", re.I)
CAPSULE = re.compile(r"vault/capsules/tropo-[^/]+\.capsule\.md\Z")
PROVENANCE_KEY = "s5_uid_rule_sweep_2026_09_05"
NEW_PATHS = frozenset({MANIFEST, "vault/tools/scripts/sweep-uid-rules.py",
    "vault/tools/tests/test_no_hard_coded_uid_length.py",
    "vault/tools/tests/test_release_auth_uid_shape.py"})
RUNTIME_PATH = ".tropo/scripts/lib/release_authorization.py"
REGISTRY = "vault/capsules/mint-registry.json"
RETAINED = frozenset({"historical", "authoritative_explanation",
                      "non_governed_identity", "protected_live_rule"})


class SweepError(ValueError):
    pass


class UniqueLoader(yaml.SafeLoader):
    """Reject duplicate mapping keys, including nested frontmatter mappings."""


def _unique_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise SweepError(f"duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
                             _unique_mapping)


def frontmatter(text):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, 0
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise SweepError("unclosed YAML frontmatter")
    try:
        value = yaml.load("".join(lines[1:end]), Loader=UniqueLoader)
    except yaml.YAMLError as exc:
        raise SweepError(str(exc)) from exc
    if not isinstance(value, dict):
        raise SweepError("frontmatter must be a mapping")
    return value, end + 1


def sections(text):
    """Real heading spans; fenced example headings never close a section."""
    lines = text.splitlines(keepends=True)
    # Shipped scaffold placeholders need not be valid YAML until filled. Parse
    # their closed frontmatter boundary without interpreting those values.
    fm_end = 0
    if lines and lines[0].strip() == "---":
        fm_end = next((i+1 for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if fm_end is None:
            raise SweepError("unclosed YAML frontmatter")
    headings, fence = [], None
    for i, line in enumerate(lines):
        if i < fm_end:
            continue
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if match:
            mark = match[1]
            if fence is None:
                fence = (mark[0], len(mark))
            elif mark[0] == fence[0] and len(mark) >= fence[1] and not match[2].strip():
                fence = None
            continue
        match = re.match(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match and fence is None:
            headings.append((i, len(match[1]), match[2]))
    result = []
    for pos, (start, level, title) in enumerate(headings):
        end = next((s for s, lev, _ in headings[pos+1:] if lev <= level), len(lines))
        result.append({"start": start + 1, "end": end, "title": title,
                       "text": "".join(lines[start:end])})
    return result


def protected_sections(text):
    result = []
    for section in sections(text):
        title = re.sub(r"^(?:§\s*)?(?:\d+(?:\.\d+)*[.)]?\s+)?", "", section["title"])
        if re.match(r"§?Template\b", title, re.I):
            result.append(dict(section, kind="inline_template"))
        elif re.match(r"(?:Changelog|History|Version History|Revision History)\b", title, re.I):
            result.append(dict(section, kind="history"))
    return result


def is_guidance_path(path):
    p = Path(path)
    if CAPSULE.fullmatch(path):
        return True
    return p.suffix in {".md", ".yaml", ".yml", ".json"} and any(
        path.startswith(base + "/") for base in
        ("vault/skills", "vault/templates", ".tropo/schema", ".tropo/concierge"))


def editable_prose_path(path):
    if CAPSULE.fullmatch(path):
        return True
    if path.startswith("vault/templates/"):
        return Path(path).suffix in {".md", ".yaml", ".yml"}
    return Path(path).suffix == ".md" and any(path.startswith(p + "/") for p in
        ("vault/skills", ".tropo/schema", ".tropo/concierge"))


def guidance_files(root):
    paths = set((root / "vault/capsules").glob("tropo-*.capsule.md"))
    for base in ("vault/skills", "vault/templates", ".tropo/schema", ".tropo/concierge"):
        paths.update(p for p in (root / base).rglob("*") if p.is_file())
    return sorted(p.relative_to(root).as_posix() for p in paths
                  if is_guidance_path(p.relative_to(root).as_posix()))


def census_files(root, manifest):
    # A bound companion remains visible even outside the five discovery roots.
    return sorted(set(guidance_files(root)) | {b["path"] for b in manifest["companions"]})


def git(root, *args):
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if proc.returncode:
        raise SweepError(proc.stderr.decode(errors="replace").strip())
    return proc.stdout


def baseline_bytes(root, manifest, path):
    commit = manifest.get("baseline_commit", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SweepError("manifest requires a fixed full baseline commit")
    return _baseline_bytes(str(root), commit, path)


@functools.lru_cache(maxsize=None)
def _baseline_bytes(root, commit, path):
    try:
        return git(root, "show", f"{commit}:{path}")
    except SweepError as exc:
        raise SweepError(f"cannot read pinned source baseline {commit}:{path}; "
                         f"source Git history must contain this fixed commit ({exc})") from exc


def unique_span(text, line):
    """Exact baseline context makes repeated placeholder lines unambiguous."""
    lines = text.splitlines(keepends=True)
    for radius in range(len(lines)):
        lo, hi = max(0, line-1-radius), min(len(lines), line+radius)
        value = "".join(lines[lo:hi])
        if text.count(value) == 1:
            return {"start": lo+1, "end": hi, "text": value, "line_offset": line-1-lo}
    raise SweepError("could not construct an unambiguous span")


def locate_span(text, span, path):
    exact = span["text"]
    if not exact or text.count(exact) != 1:
        raise SweepError(f"{path}:{span['start']}: missing, changed or duplicated classified span")
    return text[:text.index(exact)].count("\n") + 1 + span.get("line_offset", 0)


def uid_schema_pattern():
    # JSON Schema uses search semantics; (?![\s\S]) rejects even a final newline.
    alternatives = "|".join("[0-9a-f]{%d}" % n for n in sorted(UID_SHAPES, reverse=True))
    return "^(?:" + alternatives + ")(?![\\s\\S])"


def transform_schema(text):
    original = json.loads(text)
    old = original["$defs"]["uid"]
    target = dict(old, pattern=uid_schema_pattern(),
        description="Lowercase governed UID as minted; supported shapes are defined by governed_path.UID_SHAPES.")
    result = text
    for key in ("pattern", "description"):
        before = json.dumps(old[key], ensure_ascii=False)
        after = json.dumps(target[key], ensure_ascii=False)
        needle = json.dumps(key) + ": " + before
        if old[key] != target[key]:
            if result.count(needle) != 1:
                raise SweepError(f"ambiguous typed-schema {key} edit")
            result = result.replace(needle, json.dumps(key) + ": " + after, 1)
    parsed = json.loads(result)
    parsed["$defs"]["uid"] = old
    if parsed != original:
        raise SweepError("schema edit changed a value outside $defs.uid pattern/description")
    return result


def transform_prose(text, rows, path):
    if not editable_prose_path(path):
        raise SweepError(f"{path}: not an editable prose path")
    lines = text.splitlines(keepends=True)
    protected = protected_sections(text) if CAPSULE.fullmatch(path) else []
    for row in rows:
        if row["classification"] != "editable_guidance":
            continue
        n = row["baseline_line"]
        if any(s["start"] <= n <= s["end"] for s in protected):
            raise SweepError(f"{path}:{n}: proposed edit in protected section")
        if lines[n-1] != row["before"]:
            raise SweepError(f"{path}:{n}: proposed edit does not match baseline bytes")
        lines[n-1] = row["after"]
    return "".join(lines)


def add_provenance(text, manifest):
    fm, end = frontmatter(text)
    lines = text.splitlines(keepends=True)
    note = manifest["provenance"]
    # Existing attribution lives in a distinct note; existing S5 text is immutable.
    if PROVENANCE_KEY not in fm or (
            fm[PROVENANCE_KEY] != note["note"] and not str(fm[PROVENANCE_KEY]).startswith(note["note"])
            and note["followup_key"] not in fm):
        key = PROVENANCE_KEY if PROVENANCE_KEY not in fm else note["followup_key"]
        value = note["note"] + " Prior modification attribution: " + repr({
            k: str(fm[k]) for k in ("modified", "modified_by") if k in fm}) + "."
        lines.insert(end-1, key + ": " + json.dumps(value, ensure_ascii=False) + "\n")
    for field in ("modified", "modified_by"):
        value = note[field]
        hits = [i for i, line in enumerate(lines[:end]) if line.startswith(field + ":")]
        replacement = field + ": " + json.dumps(value) + "\n"
        if hits:
            lines[hits[0]] = replacement
        else:
            lines.insert(end-1, replacement)
    result = "".join(lines)
    frontmatter(result)
    return result


def expected_text(root, manifest, path):
    text = baseline_bytes(root, manifest, path).decode("utf-8")
    if path == SCHEMA:
        return transform_schema(text)
    rows = [r for r in manifest["candidates"] if r["path"] == path]
    edits = [r for r in rows if r["classification"] == "editable_guidance"]
    if not edits:
        return text
    if path in {b["path"] for b in manifest["companions"]}:
        raise SweepError(f"{path}: capsule-bound companion is protected")
    result = transform_prose(text, edits, path)
    if CAPSULE.fullmatch(path):
        result = add_provenance(result, manifest)
    return result


def census(root, manifest, texts=None):
    """Classify every current hit; exceptions must still be exact and unique."""
    sources = texts if texts is not None else {
        p: (root / p).read_text() for p in census_files(root, manifest)}
    survivors, covered, errors = [], set(), []
    for row in manifest["candidates"]:
        path, kind = row["path"], row["classification"]
        if kind not in RETAINED:
            continue
        if not row.get("reason") or kind == "protected_live_rule" and not row.get("followup"):
            errors.append(f"{path}: unreasoned classification or protected issue without follow-up")
            continue
        try:
            n = locate_span(sources.get(path, ""), row["span"], path)
            line = sources[path].splitlines()[n-1]
            if not EXPANDED.search(line):
                raise SweepError(f"{path}:{n}: expired exception has no candidate")
            covered.add((path, n))
            survivors.append(dict(row, current_line=n, current_text=line))
        except SweepError as exc:
            errors.append(str(exc))
    original_count = expanded_count = 0
    for path, text in sorted(sources.items()):
        for n, line in enumerate(text.splitlines(), 1):
            original_count += bool(ORIGINAL.search(line))
            if not EXPANDED.search(line):
                continue
            expanded_count += 1
            if (path, n) in covered:
                continue
            if path == SCHEMA and json.loads(text)["$defs"]["uid"]["pattern"] == uid_schema_pattern():
                survivors.append({"path": path, "current_line": n, "current_text": line,
                    "classification": "executable_schema", "reason": "Typed schema; CodeSeams checks admission parity."})
                continue
            errors.append(f"{path}:{n}: unclassified active UID rule: {line}")
    if errors:
        raise SweepError("\n".join(errors))
    return original_count, expanded_count, survivors


def validate_manifest(root, manifest):
    paths = git(root, "ls-tree", "-r", "--name-only", manifest["baseline_commit"]).decode().splitlines()
    actual = {p for p in paths if is_guidance_path(p)}
    if actual != set(manifest["guidance_paths"]):
        raise SweepError("baseline guidance inventory differs from the pinned manifest")
    histories = {p for p in paths if p.startswith("vault/capsules/") and p.endswith(".history.md")}
    if histories != set(manifest["history_paths"]):
        raise SweepError("baseline history inventory differs from the pinned manifest")
    bindings = []
    for path in sorted(p for p in actual if CAPSULE.fullmatch(p)):
        fm,_ = frontmatter(baseline_bytes(root,manifest,path).decode())
        if fm.get("mint_template"):
            bindings.append((path,fm["mint_template"],{k:v for k,v in fm.items() if k.startswith("mint_template")}))
    if bindings != [(b["capsule"],b["path"],b["binding"]) for b in manifest["companions"]]:
        raise SweepError("companion inventory must resolve from pinned capsule bindings")
    for row in manifest["candidates"]:
        if row["classification"] not in RETAINED | {"editable_guidance", "executable_schema"}:
            raise SweepError(f"{row['path']}: unclassified candidate")
        before = baseline_bytes(root, manifest, row["path"]).decode()
        if before.splitlines(keepends=True)[row["baseline_line"]-1] != row["before"]:
            raise SweepError(f"{row['path']}: baseline candidate mismatch")
        locate_span(before, row["span"], row["path"])
    census_paths = actual | {b["path"] for b in manifest["companions"]}
    expected_hits = {(p, n) for p in census_paths for n, line in enumerate(
        baseline_bytes(root, manifest, p).decode().splitlines(), 1) if EXPANDED.search(line)}
    rows = [(r["path"], r["baseline_line"]) for r in manifest["candidates"]]
    if len(set(rows)) != len(rows) or expected_hits != set(rows):
        raise SweepError("manifest must classify every baseline candidate exactly once")


def implementation_source(root, manifest, path):
    """Separate source from operator scratch and governed evidence records.

    This is the reviewed implementation diff, not an operator-workspace gate.
    Record exclusions never authorize a runtime reader or pipeline definition.
    """
    parts = Path(path).parts
    if any(parts[i:i+2] == (".tropo-capsule", "workspace") for i in range(len(parts)-1)):
        return False
    suffix = Path(path).suffix
    if path.startswith("vault/events/") and suffix == ".jsonl":
        return False
    if any(path.startswith(p + "/") for p in
           ("vault/pipeline-runs", "vault/loop-runs", "playbook-runs")) and suffix in {
               ".md", ".json", ".jsonl", ".log", ".txt"}:
        return False
    if path.startswith("agents/sa/") and "activation-log" in parts and suffix == ".md":
        return False
    if path.startswith("vault/files/") and suffix == ".md":
        # Check both versions: changing a pipeline definition's discriminator
        # to 'task' cannot disguise a runtime edit as evidence.
        texts = []
        if (root/path).is_file():
            texts.append((root/path).read_text())
        try:
            texts.append(baseline_bytes(root,manifest,path).decode())
        except SweepError:
            pass  # A new record has only current bytes.
        record_types = {"dev-spec", "test-spec", "design-spec", "arch-spec", "design-brief",
                        "task", "note", "activation", "pipeline-run", "test-run", "completion-report"}
        try:
            if texts and all(frontmatter(t)[0].get("type") in record_types for t in texts):
                return False
        except SweepError:
            pass
    return True


def preservation(root, manifest, *, overrides=None, check_paths=True):
    """Assert exact allowed baseline transformations, including untouched files."""
    overrides = overrides or {}
    paths = set(manifest["guidance_paths"]) | set(manifest["history_paths"]) | {
        c["path"] for c in manifest["companions"]}
    for path in sorted(paths):
        actual = overrides.get(path, (root/path).read_bytes() if (root/path).is_file() else None)
        if actual is None:
            raise SweepError(f"{path}: baseline file missing")
        if path in manifest["guidance_paths"]:
            expected = expected_text(root, manifest, path).encode()
        else:
            expected = baseline_bytes(root, manifest, path)
        if actual != expected:
            raise SweepError(f"{path}: differs from pinned baseline plus classified edits")
        if CAPSULE.fullmatch(path):
            frontmatter(actual.decode())
    if check_paths:
        changed = set(git(root, "diff", "--name-only", manifest["baseline_commit"], "--").decode().splitlines())
        changed.update(git(root, "ls-files", "--others", "--exclude-standard").decode().splitlines())
        permitted = set(manifest["changed_prose_paths"]) | NEW_PATHS | {SCHEMA, RUNTIME_PATH, REGISTRY}
        forbidden = {p for p in changed - permitted if implementation_source(root,manifest,p)}
        if forbidden:
            raise SweepError("undeclared diff paths: " + ", ".join(sorted(forbidden)))


def plan(root, manifest):
    validate_manifest(root, manifest)
    for path in manifest["history_paths"]:
        if (root/path).read_bytes() != baseline_bytes(root,manifest,path):
            raise SweepError(f"{path}: history differs from pinned source baseline")
    sources, changes = {}, []
    for path in census_files(root, manifest):
        current = (root/path).read_text()
        sources[path] = current
        if path not in manifest["guidance_paths"] and path not in {b["path"] for b in manifest["companions"]}:
            continue  # census below names any newly planted bad guidance.
        baseline = baseline_bytes(root, manifest, path).decode()
        target = expected_text(root, manifest, path)
        if current not in (baseline, target):
            raise SweepError(f"{path}: changed outside this exact classified amendment")
        if current != target:
            changes.append((path, current, target))
            sources[path] = target
    result = census(root, manifest, sources)
    return changes, result


def report(changes, result):
    for path, before, after in changes:
        old, new = before.splitlines(), after.splitlines()
        for tag, a, b, c, d in difflib.SequenceMatcher(a=old, b=new).get_opcodes():
            if tag != "equal":
                print(f"{path}:{a+1}: " + "\\n".join(old[a:b]) + " → " + "\\n".join(new[c:d]))
    original, expanded, survivors = result
    for row in survivors:
        print(f"{row['path']}:{row['current_line']}: [{row['classification']}] "
              f"{row['current_text']} — {row['reason']}" +
              (f" Follow-up: {row['followup']}" if row.get("followup") else ""))
    issues = [r for r in survivors if r["classification"] == "protected_live_rule"]
    print(f"Proposed files: {len(changes)}; survivor census: original={original}, expanded={expanded}")
    print(f"UNRESOLVED PROTECTED LIVE-RULE ISSUES: {len(issues)}")
    for row in issues:
        print(f"  {row['path']}:{row['current_line']} → {row['followup']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((args.manifest or root / MANIFEST).read_text())
    try:
        changes, result = plan(root, manifest)
        report(changes, result)
        if args.apply:
            # All files/classifications are checked before the first write.
            for path, _, after in changes:
                (root/path).write_text(after)
            print(f"Applied {len(changes)} files; regenerate mint-registry separately.")
    except (SweepError, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
