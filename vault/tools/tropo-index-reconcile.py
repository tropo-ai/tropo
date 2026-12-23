#!/usr/bin/env python3
"""Index reconciler: every governed file under vault/files/ must have a row
in the current or archive index union. Any mint-governed entry without one
is indexed via tropo-rebuild-index.py --only (the named cure, bba40cd7 floor).

Closes the class in f015b64da757: the full rebuild's verified cache never
reconciles hand-authored files; this tool is the presence backstop. Run it
after any rebuild, or on schedule (fleet-ops). Exit 0 = union complete
(or reconciled); exit 1 = files remain invisible after the attempt.
"""
import argparse, glob, json, re, subprocess, sys

GOVERNED_TYPES = {
    'task', 'design-brief', 'design-spec', 'dev-spec', 'arch-spec', 'test-spec',
    'decision', 'release-plan', 'document', 'project', 'playbook', 'activation',
    'kb-article', 'loop', 'tool', 'skill', 'pipeline',
}

def union_uids():
    uids = set()
    for path in ('vault/00-index.jsonl', 'vault/00-archive-index.jsonl'):
        try:
            for line in open(path):
                try:
                    u = json.loads(line).get('uid')
                    if u: uids.add(u)
                except Exception:
                    pass
        except FileNotFoundError:
            pass
    return uids

def main():
    # It takes no options; --help explains it and an unknown one is refused, where both once ran the repair.
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    union = union_uids()
    missing = []
    for f in glob.glob('vault/files/*.md'):
        try:
            head = open(f).read(4000)
        except Exception:
            continue
        m = re.search(r'^uid:\s*["\']?([0-9a-f]{8,12})["\']?\s*$', head, re.M)
        t = re.search(r'^type:\s*["\']?([a-z-]+)', head, re.M)
        if not m or not t or t.group(1) not in GOVERNED_TYPES:
            continue
        if m.group(1) not in union:
            missing.append((m.group(1), f))
    if not missing:
        print(f'index reconciler: union complete over {len(glob.glob("vault/files/*.md"))} governed files')
        return 0
    print(f'index reconciler: {len(missing)} invisible entr(y/ies), applying the named cure:')
    failed = []
    for u, f in missing:
        r = subprocess.run([sys.executable, 'vault/tools/tropo-rebuild-index.py', '--only', u],
                           capture_output=True, text=True)
        ok = 'freshened' in r.stdout or 'updated' in r.stdout
        print(('  reconciled ' if ok else '  FAILED    ') + f'{u} ({f})')
        if not ok:
            failed.append(u)
    return 1 if failed else 0

if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
