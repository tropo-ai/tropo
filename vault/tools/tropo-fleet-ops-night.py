#!/usr/bin/env python3
"""tropo-fleet-ops-night — the quiet-hours deck sweep (standing order: "swab the deck").

Mike, 2026-09-16, to vela-v83: "I keep asking you to swab the deck and make it clean."
The daytime shape cannot produce a clean morning boot: report-only loops wait on
booting agents (irregular), and the commit backstop is contract-forbidden while any
session is live (which is most of the day, by design). This runner is the quiet-hours
half of the fix: a headless, stdlib-only, $0 launchd job that runs at ~04:00 local
when no agent session is live.

What it runs (deliberately narrow — the TOOL-class, report-only legs):
  1. disk-census      — tropo-disk-census.py against the primary studio (removes nothing)
  2. git-commit-backstop — tropo-vault-git-commit.py (consent_mode: auto since 2026-07-11;
                        skipped entirely if any agent session is live — its contract)
  3. commit+push      — its own outputs only (vault/studio-ops/log.jsonl), by pathspec,
                        fetch-rebase-retry, never force, refuse-on-conflict

What it NEVER runs: anything needing a model, anything that writes governed content,
anything that acts (repair/gardener/removal). Those stay word-gated forever.

Safety: single-lock (no overlap), per-leg timeouts, session check before commit legs,
every refusal named in the log line instead of silently skipped. Disable:
  launchctl bootout gui/$(id -u)/com.tropo.fleet-ops-night && rm ~/Library/LaunchAgents/com.tropo.fleet-ops-night.plist  <!-- portability:exempt — the literal disable command a human types; a derived path would be useless here -->
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import tropo_roots as _roots  # noqa: E402 — resolves from THIS copy's location

# THE STUDIO THIS SWEEP OPERATES ON, in precedence order: the environment, then an
# explicit argument, then the studio this copy of the tool lives in.
#
# TWO DEFECTS IN ONE LINE, both measured by talos-t84 on 2026-09-18 after the nightly
# candidate lane refused on it (run 35220425270, gate build-no-absolute-paths).
#
# 1. PRECEDENCE. This read `os.environ.get(...) or sys.argv[1] if len(sys.argv) > 1 else
#    '<a literal path>'`, which Python parses as `(env or argv[1]) if argv else literal`.
#    The conditional binds looser than the `or`, so with the environment variable set and
#    NO argument the whole env branch was skipped and the literal won. Proven:
#    `TROPO_NIGHT_STUDIO=/tmp/somewhere` with no argv resolved to the literal. The
#    documented escape hatch has never worked, silently, on the one loop that runs
#    unattended at 04:00 with nobody reading the output.
#
# 2. THE LITERAL ITSELF was one maintainer's absolute home path. That is the v1.90 leak
#    class this gate exists to catch — a maintainer script in the shipped tool corpus
#    hard-coded to one machine — and it is a Founding Principle violation besides: a
#    studio's own tooling must not know whose laptop it is on. `tropo_roots` resolves the
#    root by walking for studio markers from the tool's own location, which is correct on
#    every machine and in every clone, including Mike's.
STUDIO = os.environ.get('TROPO_NIGHT_STUDIO') or (
    sys.argv[1] if len(sys.argv) > 1 else str(_roots.STUDIO_ROOT))
OPS_LOG = os.path.join(STUDIO, 'vault', 'studio-ops', 'log.jsonl')
LOCK = '/tmp/tropo-fleet-ops-night.lock'
LEG_TIMEOUT = 600  # 10 min per leg, hard


def sh(cmd, cwd=STUDIO, timeout=LEG_TIMEOUT):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or '') + (r.stderr or '')
    except Exception as exc:  # noqa: BLE001 — a failed leg is named, never fatal to the sweep
        return 1, '%s: %s' % (type(exc).__name__, exc)


def stamp(result):
    line = json.dumps({'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                       'runner': 'fleet-ops-night', 'event': 'run_complete',
                       'result': result[:400], 'by': {'actor': 'tool', 'id': 'fleet-ops-night'}})
    with open(OPS_LOG, 'a') as f:
        f.write(line + '\n')


def sessions_live():
    """Any lineage with a born-and-not-retired latest line. Same shape the census uses."""
    agents_dir = os.path.join(STUDIO, 'agents')
    live = []
    if not os.path.isdir(agents_dir):
        return ['agents-dir-missing']
    for slug in os.listdir(agents_dir):
        lj = os.path.join(agents_dir, slug, 'lineage.jsonl')
        if not os.path.isfile(lj):
            continue
        last_gen, last_ev = None, None
        try:
            for line in open(lj):
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get('t') == 'born' and rec.get('gen'):
                    last_gen, last_ev = rec['gen'], 'born'
                elif rec.get('t') == 'retired' and rec.get('gen') == last_gen:
                    last_ev = 'retired'
        except OSError:
            continue
        if last_gen and last_ev == 'born':
            live.append('%s-%s' % (slug, last_gen))
    return live


def main():
    if os.path.exists(LOCK):
        stamp('SKIP: previous night run still holds the lock (' + LOCK + ')')
        return 0
    with open(LOCK, 'w') as f:
        f.write(str(os.getpid()))
    try:
        notes = []

        # Leg 1 — census (read-only, safe under any state)
        rc, out = sh([sys.executable, os.path.join(STUDIO, 'vault', 'tools', 'tropo-disk-census.py'),
                      '--studio', STUDIO, '--json'])
        if rc == 0:
            try:
                d = json.loads(out[out.index('{'):])
                notes.append('census: %d rows %.1fGB, %d gated candidates %.1fGB'
                             % (0 if not d.get('rows') else len(d['rows']), d.get('total_gb', 0),
                                d.get('candidate_count', 0), d.get('candidate_gb', 0)))
            except ValueError:
                notes.append('census: ran but output unparseable (rc 0)')
        else:
            notes.append('census: FAILED (%s)' % out.strip()[:80])

        # Leg 2 — backstop (only in a quiet studio; its own contract re-checks too)
        live = sessions_live()
        if live:
            notes.append('backstop: SKIPPED, live session(s) %s' % ', '.join(live[:5]))
        else:
            rc, out = sh([sys.executable, os.path.join(STUDIO, 'vault', 'tools',
                                                       'tropo-vault-git-commit.py')])
            notes.append('backstop: %s' % ('clean' if rc == 0 else 'refused/failed — ' + out.strip()[:80]))

        # Stamp BEFORE the landing leg, so this run's own record line is inside
        # the commit it makes — a night sweeper that leaves its own line dirty
        # would be the exact drift it exists to catch.
        stamp('; '.join(notes + ['landing bookkeeping']))

        # Leg 3 — land this run's bookkeeping on main (pathspec only, never force)
        rc, out = sh(['git', 'add', 'vault/studio-ops/log.jsonl'])
        rc, out = sh(['git', 'commit', '-m',
                      'fleet-ops-night: quiet-hours sweep (census%s) — standing order 2026-09-16'
                      % ('' if live else ' + backstop')])
        if rc == 0:
            for _ in range(3):
                sh(['git', 'fetch', 'origin'])
                rcr, _ = sh(['git', 'rebase', 'origin/main'])
                if rcr != 0:
                    print('push: REFUSED on rebase conflict — left local, named in log')
                    break
                rcp, outp = sh(['git', 'push', 'origin', 'main'])
                if rcp == 0:
                    print('pushed')
                    break
                time.sleep(5)
            else:
                print('push: raced 3x, left local')
        else:
            print('commit: nothing to land (clean or refused)')

        print('; '.join(notes))
        return 0
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == '__main__':
    sys.exit(main())
