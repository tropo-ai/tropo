#!/usr/bin/env python3
"""Mutation driver for test_index_fm_verdict_f01565bfd042.py (task f01565bfd042; Talos T112).

    mutate_index_fm_verdict_f01565bfd042.py            baseline, then every mutant: each must turn the suite RED
    mutate_index_fm_verdict_f01565bfd042.py --check    count only: print each mutant and how often its anchor is found

A mutant is graded RED only when the suite reports failures and NO errors (an error is a mutant that broke the harness, not one
the controls caught). A mutation must take: every anchor is found exactly once and the text changes. The mutation is made in a
SCRATCH COPY of vault/tools (without its tests), and the suite is pointed at it with TROPO_TOOLS_UNDER_TEST while the census
still reads this vault (TROPO_ROOT_UNDER_TEST), so the real tree is never edited. Raw output: mutation-logs/ beside this file.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
ROOT = TOOLS.parents[1]
SUITE = HERE / "test_index_fm_verdict_f01565bfd042.py"
LOGS = HERE / "mutation-logs-f01565bfd042"

REBUILD = "tropo-rebuild-index.py"
VERDICT = "lib/frontmatter_verdict.py"

STAMP_CALL = ("            _parse, _digest, _strict_type = frontmatter_verdict.verdict(verdict_text)\n"
              "            record[frontmatter_verdict.KEY_PARSE] = _parse\n"
              "            record[frontmatter_verdict.KEY_SHA256] = _digest\n"
              "            if _strict_type is not None:\n"
              "                record[frontmatter_verdict.KEY_TYPE] = _strict_type\n")
STAMP_NO_TYPE = ("            _parse, _digest, _strict_type = frontmatter_verdict.verdict(verdict_text)\n"
                 "            record[frontmatter_verdict.KEY_PARSE] = _parse\n"
                 "            record[frontmatter_verdict.KEY_SHA256] = _digest\n")

MUTANTS = [
    ("M1 the verdict is taken with the indexer's own splitter and parser, not the board's",
     REBUILD,
     STAMP_CALL,
     "            _own = split_frontmatter(verdict_text)\n"
     "            try:\n"
     "                _yaml_safe_load(_own)\n"
     "                _v = 'ok'\n"
     "            except Exception:\n"
     "                _v = 'unreadable'\n"
     "            record[frontmatter_verdict.KEY_PARSE] = _v\n"
     "            record[frontmatter_verdict.KEY_SHA256] = hashlib.sha256((_own or verdict_text).encode('utf-8')).hexdigest()\n"),
    ("M2 the hash is of the whole file text, not the front matter", VERDICT,
     "    return OK, _sha(front), strict_type(parsed)\n", "    return OK, _sha(text), strict_type(parsed)\n"),
    ("M3 the verdict is never written to the row", REBUILD, STAMP_CALL, "            pass\n"),
    ("M4 an unreadable file is recorded as ok", VERDICT,
     "    except roadmap.UnreadableRoadmap:\n        return UNREADABLE, _sha(front), None\n",
     "    except roadmap.UnreadableRoadmap:\n        return OK, _sha(front), None\n"),
    ("M5 the text is read without newline translation (the board translates)", REBUILD,
     "            verdict_text = filepath.read_text(encoding='utf-8', errors='replace')\n",
     "            verdict_text = filepath.read_bytes().decode('utf-8', errors='replace')\n"),
    ("M6 the verdict's files are not derivation inputs", REBUILD,
     "    'vault/tools/lib/frontmatter_verdict.py',\n    'vault/tools/lib/roadmap.py',\n    'vault/tools/lib/fast_yaml.py',\n", ""),
    ("M7 a clean file is recorded as unreadable", VERDICT,
     "    return OK, _sha(front), strict_type(parsed)\n", "    return UNREADABLE, _sha(front), strict_type(parsed)\n"),
    ("M8 every row is stamped, not only the rows that mention a word", REBUILD,
     "    if frontmatter_verdict.row_mentions(record, filepath.name):\n", "    if True:\n"),
    ("M9 the stamp decision ignores the file name (a row whose only mention is its path is left unstamped)", REBUILD,
     "    if frontmatter_verdict.row_mentions(record, filepath.name):\n", "    if frontmatter_verdict.row_mentions(record):\n"),
    ("M10 the board's second word is missing from the shared list", VERDICT,
     'TRIGGER_WORDS = ("release-plan", "roadmap")\n', 'TRIGGER_WORDS = ("release-plan",)\n'),
    ("M11 the mention test reads the title only, not the bytes the writer writes", VERDICT,
     '        line = json.dumps(candidate, separators=(",", ":")).encode("utf-8")\n',
     '        line = json.dumps(candidate.get("title"), separators=(",", ":")).encode("utf-8")\n'),
    ("M12 an unreadable verdict is never written (the a0e0f101 row is left looking like an old index)", REBUILD, STAMP_CALL,
     "            _v = frontmatter_verdict.verdict(verdict_text)\n"
     "            if _v[0] == 'ok':\n"
     "                record[frontmatter_verdict.KEY_PARSE] = _v[0]\n"
     "                record[frontmatter_verdict.KEY_SHA256] = _v[1]\n"
     "                record[frontmatter_verdict.KEY_TYPE] = _v[2]\n"),
    ("M13 the stamp is dropped between process_file and the writer", REBUILD,
     "    records = _deduped\n",
     "    records = _deduped\n"
     "    for _stamped in records:\n"
     "        _stamped.pop('_fm_parse', None)\n"
     "        _stamped.pop('_fm_sha256', None)\n"),
    ("M14 _fm_type is the row's own tolerant type, not the strict reader's", REBUILD, STAMP_CALL,
     "            _parse, _digest, _strict_type = frontmatter_verdict.verdict(verdict_text)\n"
     "            record[frontmatter_verdict.KEY_PARSE] = _parse\n"
     "            record[frontmatter_verdict.KEY_SHA256] = _digest\n"
     "            if _strict_type is not None:\n"
     "                record[frontmatter_verdict.KEY_TYPE] = record.get('type')\n"),
    ("M15 _fm_type is never written", REBUILD, STAMP_CALL, STAMP_NO_TYPE),
    ("M16 _fm_type is not stripped as the finders strip the type", VERDICT,
     '    return str(front.get("type") or "").strip()\n', '    return str(front.get("type") or "")\n'),
    ("M17 the computed keys lose their underscore (an ordinary fm_* front-matter key and a computed one collide)", VERDICT,
     'KEY_PARSE, KEY_SHA256, KEY_TYPE = "_fm_parse", "_fm_sha256", "_fm_type"\n',
     'KEY_PARSE, KEY_SHA256, KEY_TYPE = "fm_parse", "fm_sha256", "fm_type"\n'),
    ("M18 the verdict module imports lib.roadmap at the top, so the board pays for a YAML loader to read two words", VERDICT,
     "OK, UNREADABLE", "from lib import roadmap\n\nOK, UNREADABLE"),
    ("M19 the stamp decision has its own word test, not the one mention predicate the board calls", VERDICT,
     "    return bool(mentions(line))\n", "    return any(word.encode() in line for word in TRIGGER_WORDS)\n"),
    ("M20 the ordinary fm_* names are on the do-not-reflect list again (a record's own fm_parse key is lost)", REBUILD,
     "    'acceptance_criteria',\n}\n", "    'acceptance_criteria',\n    'fm_parse', 'fm_sha256', 'fm_type',\n}\n"),
    ("M21 the SQLite projection drops underscore fields (the computed verdict is in the JSONL row only)", REBUILD,
     "    fm_json = json.dumps(rec, separators=(',', ':'))\n    entry_row = (\n",
     "    fm_json = json.dumps({k: v for k, v in rec.items() if not k.startswith('_')}, separators=(',', ':'))\n    entry_row = (\n"),
]


def run_suite(tools: Path, log: Path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
    env["TROPO_TOOLS_UNDER_TEST"] = str(tools)
    env["TROPO_ROOT_UNDER_TEST"] = str(ROOT)
    done = subprocess.run([sys.executable, "-B", str(SUITE)], cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=900)
    text = done.stdout + "\n--- stderr ---\n" + done.stderr
    log.write_text(text)
    failures, errors, ran = (re.search(p, text) for p in (r"failures=(\d+)", r"errors=(\d+)", r"Ran (\d+) tests?"))
    result = {"exit": done.returncode, "ran": int(ran.group(1)) if ran else None,
              "failures": int(failures.group(1)) if failures else 0, "errors": int(errors.group(1)) if errors else 0}
    if result["ran"] is None:
        return "NO RESULT", result
    if result["exit"] == 0:
        return "GREEN", result
    return ("RED" if result["failures"] > 0 and result["errors"] == 0 else "ERRORED"), result


def copy_tools(dest: Path) -> Path:
    shutil.copytree(TOOLS, dest, ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "node_modules"))
    return dest


def main():
    if "--check" in sys.argv:
        for name, rel, old, new in MUTANTS:
            text = (TOOLS / rel).read_text()
            print(f"{name}: anchor found {text.count(old)} time(s); changes the text: {text.replace(old, new, 1) != text}")
        return 0
    LOGS.mkdir(exist_ok=True)
    legs, bad = [], 0
    verdict, result = run_suite(TOOLS, LOGS / "baseline.log")
    legs.append(("baseline (the changed tree)", "GREEN", verdict, result))
    for i, (name, rel, old, new) in enumerate(MUTANTS, 1):
        text = (TOOLS / rel).read_text()
        if text.count(old) != 1 or text.replace(old, new, 1) == text:
            legs.append((name, "RED", "DID NOT TAKE", {}))
            continue
        scratch = Path(tempfile.mkdtemp(prefix="fm-verdict-mutant-", dir=os.environ.get("TMPDIR") or None))
        try:
            tools = copy_tools(scratch / "vault" / "tools")
            (tools / rel).write_text(text.replace(old, new, 1))
            verdict, result = run_suite(tools, LOGS / f"mutant-{i}.log")
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        legs.append((name, "RED", verdict, result))
    for name, want, got, result in legs:
        ok = want == got
        bad += 0 if ok else 1
        print(f"{'ok ' if ok else 'BAD'} {name}: wanted {want}, got {got} {result}")
    print(f"{len(legs) - bad} of {len(legs)} legs as wanted")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
