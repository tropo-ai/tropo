#!/usr/bin/env python3
"""tropo-fleet-ops-night — the quiet-hours deck sweep (standing order: "swab the deck").

Mike, 2026-09-16, to vela-v83: "I keep asking you to swab the deck and make it clean."
The daytime shape cannot produce a clean morning boot: report-only loops wait on
booting agents (irregular), and the commit backstop is contract-forbidden while any
session is live (which is most of the day, by design). This runner is the quiet-hours
half of the fix: a headless, stdlib-only, $0 launchd job that runs at ~04:00 local
when no agent session is live.

What it runs (deliberately narrow — the TOOL-class legs):
  0. settle           — in the job's OWN clone only (<studios>/.crew/fleet-ops-night): fast-forward to
                        origin/main, and replay a commit an earlier night left unpushed. A shared
                        primary is never moved (f015b3316723)
  1. disk-census      — tropo-disk-census.py against the Studio it runs in (report-only)
  1b. disk-rule sweep — the same census with --remove-candidates: removes clean+merged retired or idle
                        copies under the Mike-ratified disk rule (2026-09-16), and nothing dirty,
                        unmerged or unknown
  2. git-commit-backstop — tropo-vault-git-commit.py, every night: its gate is file quiescence inside
                        the tool (it sweeps only files untouched >= 6h), not session absence
                        (Mike-ruled 2026-09-19)
  3. commit+push      — its own outputs only (vault/studio-ops/logs), by pathspec, never force. A shared
                        primary pushes directly and leaves the commit local if origin raced. The job's
                        own clone fetches, replays its own commits on origin/main and pushes once more;
                        a conflict is aborted and named.

What it NEVER runs: anything needing a model, anything that writes governed content, anything that
acts beyond the ratified disk rule (repair, gardener). Those stay word-gated forever.

Safety: single-lock (no overlap), per-leg timeouts, session check before commit legs,
every refusal named in the log line instead of silently skipped. Disable:
  launchctl bootout gui/$(id -u)/com.tropo.fleet-ops-night && rm ~/Library/LaunchAgents/com.tropo.fleet-ops-night.plist  <!-- portability:exempt — the literal disable command a human types; a derived path would be useless here -->

Running from its own clone, the job's launch settings must set TROPO_STUDIO_PRIMARY to the Studio's primary folder
(EnvironmentVariables in the plist). Without it the job does not run: it says REFUSED on stderr and writes nothing
(v1.106 item 13).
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


#: f015935d0982: the log is sharded; land the shard directory, and keep the legacy
#: path so a machine that has not yet fetched the migration still publishes what it
#: wrote there.
LANDING_PATHS = ('vault/studio-ops/logs', 'vault/studio-ops/log.jsonl')


def land_bookkeeping(studio, live):
    """Leg 3's commit: this run's bookkeeping and nothing else. Returns the
    lib.scoped_commit result, or None when neither landing path exists.

    It was `git add <the two paths>` followed by a bare `git commit`, and a bare
    commit takes the whole shared index: anything an agent left staged overnight
    would have landed on main as "fleet-ops-night". Scoped since 2026-09-23
    (argus-a193, lib/scoped_commit.py, after the same shape carried his boot files
    into a co-resident's commit)."""
    from lib import scoped_commit
    paths = [p for p in LANDING_PATHS if os.path.lexists(os.path.join(studio, p))]
    if not paths:
        return None
    done = scoped_commit.commit_paths(
        studio, paths, 'fleet-ops-night: quiet-hours sweep (census%s) — standing order 2026-09-16'
        % ('' if live else ' + backstop'))
    if not done.ok:
        print('commit: %s — %s' % (done.status, done.detail[:160]))
    return done


#: The folder the installer gives this job's own clone, under the Studios' `.crew/` (f01540e9c045). The installed job names no
#: marker, so the tool knows its own clone the way the disk census knows a standing home: by where it lives.
OWN_CLONE = ('.crew', 'fleet-ops-night')

#: What a commit THIS job makes begins with (land_bookkeeping's message; the backstop's subject). The replay below touches commits
#: that begin with one of these and refuses any other, so a person's commit in the clone is never rebased away from its base.
OWN_COMMIT_PREFIXES = ('fleet-ops-night: ', 'tropo: vault-maintenance commit backstop')


def is_own_clone(studio):
    """True when `studio` is the job's dedicated clone, `<studios>/.crew/fleet-ops-night`. Nobody works in it, so bringing it level
    with origin is safe there. It is false for the shared primary (argo-os/): a live session leaves that dirty, which is why it
    pushes directly and is never moved (the measured defect of 2026-09-17/18, kept below)."""
    return tuple(os.path.abspath(studio).split(os.sep)[-2:]) == OWN_CLONE


def _say_it_is_the_job(studio):
    """v1.106 item 13. In its own clone the job says it is the job, so what it sends as an agent is not taken for that
    agent in another's folder."""
    if is_own_clone(studio):
        os.environ['TROPO_CREW_JOB'] = OWN_CLONE[1]


def _crew_refusal(studio):
    """WHICH Studio the job serves comes from its launch settings, TROPO_STUDIO_PRIMARY, never from the clone."""
    _say_it_is_the_job(studio)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from lib import scoped_commit
    return scoped_commit.crew_refusal(studio)


def _git(studio, *args, timeout=60):
    """(returncode, stdout, stderr), apart: git prints gc warnings on stderr, and a commit count read from the joined text is a lie."""
    try:
        r = subprocess.run(['git', '-C', studio] + list(args), capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as exc:  # noqa: BLE001 — named by the caller, never fatal to the sweep
        return 1, '', '%s: %s' % (type(exc).__name__, exc)


def _one_line(text, limit=100):
    """Git's stderr is several lines, and stamp() keeps only the first 400 characters of the whole record: a note that is long or
    spans lines would crowd the census and backstop results out of the night's one row."""
    return ' '.join(str(text).split())[:limit]


def _mid_rebase(studio):
    for name in ('rebase-merge', 'rebase-apply'):
        rc, path, _ = _git(studio, 'rev-parse', '--git-path', name)
        if rc == 0 and os.path.isdir(os.path.join(studio, path)):
            return True
    return False


def rebase_own_commits(studio):
    """Fetch, then replay this tree's unpushed commits on origin/main. Returns (ok, detail, count).

    It acts only when EVERY unpushed commit is one this job made (OWN_COMMIT_PREFIXES). It never forces, resets or stashes, and a
    rebase that stops (a conflict) is aborted, so the commits stay exactly as the run left them. `ok` False always means nothing
    changed, and `detail` says why in a sentence that goes into the log line (f015b3316723)."""
    rc, _, err = _git(studio, 'fetch', 'origin', timeout=120)
    if rc != 0:
        return False, 'fetch failed (%s)' % _one_line(err), 0
    rc, listed, err = _git(studio, 'log', '--reverse', '--format=%s', 'origin/main..HEAD')
    if rc != 0:
        return False, 'could not list the unpushed commits (%s)' % _one_line(err), 0
    subjects = [s for s in listed.splitlines() if s.strip()]
    if not subjects:
        return True, 'no commit of its own to replay', 0
    foreign = [s for s in subjects if not s.startswith(OWN_COMMIT_PREFIXES)]
    if foreign:
        return False, 'a commit here is one the job did not make (%r), so nothing was rebased' % foreign[0][:60], 0
    rc, _, err = _git(studio, 'rebase', 'origin/main', timeout=120)
    if rc == 0:
        return True, '', len(subjects)
    if _mid_rebase(studio):
        _git(studio, 'rebase', '--abort')
        if _mid_rebase(studio):
            return False, 'rebase stopped on a conflict and could NOT be aborted: this clone is mid-rebase and needs a person', 0
        return False, 'rebase stopped on a conflict (aborted; the commits are as the run left them)', 0
    return False, 'rebase refused (%s)' % _one_line((err.splitlines() or ['no reason given'])[0]), 0


def settle_own_clone(studio):
    """Leg 0: in the job's own clone, start the run level with origin. Returns notes for the log line; none for a primary.

    Fast-forwards when the clone is behind (scoped_commit.integrate_before_commit, the same read tropo-commit does), and replays a
    commit an earlier night left unpushed when origin has also moved. Without this, one lost race froze the clone: the clone sync
    refuses a clone holding an unpushed commit, and no session ever opens it (f015b3316723). It does not re-exec: the legs that
    matter run as subprocesses from the tree it has just brought level."""
    if not is_own_clone(studio):
        return []
    from lib import scoped_commit
    state = scoped_commit.integrate_before_commit(studio)
    notes = [_one_line(n, 120) for n in state.notes]
    if not state.ok:
        notes.append('cannot fast-forward: %s' % _one_line(state.detail, 120))
    elif state.ahead and state.behind:
        ok, detail, count = rebase_own_commits(studio)
        notes.append('rebased %d stranded commit(s) onto origin/main' % count if ok and count
                     else 'stranded commit(s) NOT rebased: %s' % detail)
    elif state.ahead:
        notes.append('%d unpushed commit(s) from an earlier night ride along with tonight\'s push' % state.ahead)
    return ['clone: ' + n for n in notes]


def push_bookkeeping(studio):
    """Leg 3's push. Returns the line main() prints.

    A shared primary: a direct push only — NO rebase, NO autostash. Measured defect this keeps cured (2026-09-17/18): rebase on the
    shared primary refused both nights because live sessions leave it dirty, so the stamps reached main only by riding other
    sessions' pushes. A 4AM push lands almost always (quiet window); when origin raced us anyway, the local commit stays for the
    morning session to carry, named here, never forced.

    The job's own clone has no morning session and no co-resident: it fetches, replays its own commits on origin/main and pushes
    ONCE more, so one lost race no longer freezes it (f015b3316723)."""
    wrong_studio = _crew_refusal(studio)
    if wrong_studio:
        return 'push: refused, left local (%s)' % _one_line(wrong_studio)
    rcp, outp = sh(['git', 'push', 'origin', 'HEAD:main'], cwd=studio)
    if rcp == 0:
        return 'pushed'
    if not is_own_clone(studio):
        return 'push: origin raced (left local for the morning session, named here): %s' % outp.strip()[:100]
    ok, detail, count = rebase_own_commits(studio)
    if not ok:
        return 'push: refused, not retried (%s); left local, named here' % detail
    rcp, outp = sh(['git', 'push', 'origin', 'HEAD:main'], cwd=studio)
    if rcp == 0:
        return 'pushed (after rebasing %d commit(s) onto origin/main)' % count
    return 'push: refused twice (left local, named here): %s' % _one_line(outp)


def stamp(result):
    # f015935d0982: appends to THIS CLONE'S shard, never the shared file. This
    # runner is the unattended 04:00 one, so it is exactly the writer most likely
    # to collide with a human machine's push and least likely to be watched when
    # it does.
    row = {'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
           'runner': 'fleet-ops-night', 'event': 'run_complete',
           'result': result[:400], 'by': {'actor': 'tool', 'id': 'fleet-ops-night'}}
    import sys as _sys
    _tools = os.path.join(STUDIO, 'vault', 'tools')
    if _tools not in _sys.path:
        _sys.path.insert(0, _tools)
    from lib import ops_log as _ops_log
    _ops_log.append_row(STUDIO, row)


def _lineage_events(text):
    """(gen, event) pairs from one lineage source."""
    out = []
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get('t') in ('born', 'retired') and rec.get('gen'):
            out.append((rec['gen'], rec['t']))
    return out


def sessions_live():
    """Any lineage with a born-and-not-retired latest line — read from BOTH the
    local tree AND origin/main, unioned. Measured defect this cures (vela-v83,
    2026-09-19): retirements happen in clones and reach the primary only via
    fetch, so a local-only read saw metis-G136 as live for two nights after she
    retired and the backstop skipped forever. Births are the mirror case (born
    locally on the primary minutes before push) — hence the UNION, which errs
    toward seeing live: the cost is a skipped night, never an unsafe sweep."""
    agents_dir = os.path.join(STUDIO, 'agents')
    if not os.path.isdir(agents_dir):
        return ['agents-dir-missing']
    sh(['git', 'fetch', 'origin'], timeout=120)
    live = []
    for slug in os.listdir(agents_dir):
        lj = os.path.join(agents_dir, slug, 'lineage.jsonl')
        events = []
        if os.path.isfile(lj):
            try:
                events.extend(_lineage_events(open(lj).read()))
            except OSError:
                pass
        rc, out = sh(['git', 'show', 'origin/main:agents/%s/lineage.jsonl' % slug], timeout=30)
        if rc == 0:
            events.extend(_lineage_events(out))
        if not events:
            continue
        # numeric gen order, never string order ('V9' vs 'V83' — vela's own
        # history contains both, and string max picks V9)
        def _gen_key(g):
            digits = ''.join(ch for ch in g if ch.isdigit())
            return int(digits) if digits else 0
        highest = max(events, key=lambda e: _gen_key(e[0]))[0]
        retired = any(g == highest and t == 'retired' for g, t in events)
        born = any(g == highest and t == 'born' for g, t in events)
        if born and not retired:
            live.append('%s-%s' % (slug, highest))
    return live


def lock_state(lock_path=LOCK):
    """f0150240df92 (vela-v86): classify the night lock as 'absent', 'live', or
    'stale:<why>'. The existence-only guard this replaces skipped silently on any
    leftover file: a crashed 2026-09-25/26 run left an EMPTY lock (hard kill
    between open-truncate and write, past the finally), and three nights of sweeps
    SKIPped while disk filled ~53 GB. Live-owner exclusion is preserved: a pid
    that answers os.kill(0) with a fresh mtime is 'live' and still SKIPs; only
    empty/garbage/unreadable, dead-pid, or >26h-aged locks recover."""
    if not os.path.exists(lock_path):
        return 'absent'
    try:
        with open(lock_path) as f:
            text = f.read().strip()
        age_h = (time.time() - os.path.getmtime(lock_path)) / 3600.0
    except OSError as exc:
        return 'stale:unreadable(%s)' % type(exc).__name__
    if not text:
        return 'stale:empty(age=%.1fh)' % age_h
    if not text.isdigit():
        return 'stale:garbage(%r, age=%.1fh)' % (text[:16], age_h)
    if age_h > 26.0:
        # legs are LEG_TIMEOUT-bound; a whole sweep cannot legitimately run 26h.
        # Belt against a dead sweep whose pid an unrelated process recycled.
        return 'stale:aged(pid=%s, %.1fh)' % (text, age_h)
    try:
        os.kill(int(text), 0)
    except ProcessLookupError:
        return 'stale:pid-dead(%s, age=%.1fh)' % (text, age_h)
    except PermissionError:
        return 'live'  # live process under another uid — conservative read
    return 'live'


def main():
    # An option is refused before anything is written. It lives HERE, inside the tool_run call, and not in
    # the __main__ guard: the telemetry coverage census (test_tool_run_telemetry T7Coverage) requires that
    # no path through the guard ends without a record, and a refusal ahead of the wrapper did (f0153453e447
    # follow-up: my 6806d21ea put it in the guard and turned that census red).
    refusal = argv_refusal(sys.argv)
    if refusal:
        print(refusal[1], file=sys.stderr if refusal[0] else sys.stdout)
        return refusal[0]
    # Before settle, fetch, census, telemetry or any write (Argus A228, 4152): the folder the job is TOLD to work in,
    # which need not be the one this script sits in. It also says it is the job, before any child tool runs.
    wrong_studio = _crew_refusal(STUDIO)
    if wrong_studio:
        print('REFUSED: %s The job takes its Studio from TROPO_STUDIO_PRIMARY in its launch settings. Nothing was '
              'written.' % wrong_studio, file=sys.stderr)
        return 1
    state = lock_state()
    if state == 'live':
        stamp('SKIP: a live night run holds the lock (' + LOCK + ')')
        return 0
    if state.startswith('stale:'):
        stamp('stale lock recovered (%s) — removed, proceeding' % state[7:])
        try:
            os.remove(LOCK)
        except OSError:
            pass
    with open(LOCK, 'w') as f:
        f.write(str(os.getpid()))
    try:
        notes = []

        # Leg 0a — settle: in the job's own clone, start level with origin (f015b3316723). Nothing for a shared primary.
        notes.extend(settle_own_clone(STUDIO))

        # Leg 0 — the low-disk alarm (maintenance plan 2026-09-25, Mike-ratified
        # "I agree. proceed"): the 09-25 incident had a crash and no alarm; now the
        # disk phones home BEFORE it fails a session. Free GB parsed from df; a crew
        # flash event fires below the threshold. Emits nothing above it.
        LOW_DISK_GB = 20.0
        try:
            df_out = subprocess.run(['df', '-g', '/System/Volumes/Data'],
                                    capture_output=True, text=True, timeout=15).stdout.splitlines()
            free_gb = float(df_out[1].split()[3]) if len(df_out) > 1 else None
        except Exception:
            free_gb = None
        if free_gb is not None and free_gb < LOW_DISK_GB:
            notes.append('LOW DISK ALARM: %.1f GB free (< %.0f) — crew flash emitted' % (free_gb, LOW_DISK_GB))
            sh([sys.executable, os.path.join(STUDIO, 'vault', 'tools', 'tropo-emit-event.py'),
                '--type', 'tropo.broadcast.crew', '--as', 'vela', '--source', '/agents/vela',
                '--lifecycle', 'evergreen', '--no-push',  # a tool's send never pushes (f015389f50fe)
                '--data', json.dumps({
                    'headline': 'LOW DISK: %.1f GB free — sweeps ran; person call may be needed' % free_gb,
                    'severity': 'flash',
                    'body': 'fleet-ops-night low-disk alarm (maintenance plan 2026-09-25). The nightly retention '
                            'sweeps have already run. If free space is still below threshold, the remaining bulk is '
                            'person-gated: see the census rows (claude-501 live sessions, live-generation worktrees, '
                            'vm_bundles while the app runs).',
                })])
        elif free_gb is not None:
            notes.append('disk: %.1f GB free (alarm threshold %.0f) — quiet' % (free_gb, LOW_DISK_GB))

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
            notes.append('census: FAILED (%s)' % out.strip()[:400])  # f0151a3b79e6: 80 chars lost the traceback (09:14Z census failure un-diagnosable from its own record)

        # Leg 1b — the ratified disk rule: remove clean+merged retired/idle copies.
        # Rule ratified 2026-09-16 (Mike via metis-g135); census classifies, this
        # re-verifies per copy at removal time. Removes nothing dirty/unmerged/unknown.
        rc, out = sh([sys.executable, os.path.join(STUDIO, 'vault', 'tools', 'tropo-disk-census.py'),
                      '--studio', STUDIO, '--remove-candidates', '--json'])
        if rc == 0:
            try:
                d = json.loads(out[out.index('{'):])
                notes.append('disk-rule sweep: removed %d (%.1fGB), reclassified-kept %d'
                             % (len(d.get('removed', [])), d.get('candidate_gb', 0),
                                len(d.get('kept_reclassified', []))))
            except ValueError:
                notes.append('disk-rule sweep: ran, output unparseable (rc 0)')
        else:
            notes.append('disk-rule sweep: FAILED (%s) — named, not silent' % out.strip()[:400])  # f0151a3b79e6: same cure — stamp() caps at 400, so this fits the row whole

        # Leg 2 — backstop (only in a quiet studio; its own contract re-checks too)
        # Mike-ruled 2026-09-19: the gate is FILE QUIESCENCE inside the tool, not
        # session absence — a never-idle studio made the old gate skip forever
        # (120h measured). Run it unconditionally; it sweeps only files untouched
        # >= 6h and keeps everything younger, named.
        live = sessions_live()
        rc, out = sh([sys.executable, os.path.join(STUDIO, 'vault', 'tools',
                                                   'tropo-vault-git-commit.py')])
        notes.append('backstop: %s%s' % ('clean' if rc == 0 else 'FAILED — ' + out.strip()[:80],
                                         ('; context: live sessions %s' % ', '.join(live[:5])) if live else ''))

        # Stamp BEFORE the landing leg, so this run's own record line is inside
        # the commit it makes — a night sweeper that leaves its own line dirty
        # would be the exact drift it exists to catch.
        stamp('; '.join(notes + ['landing bookkeeping']))

        # Leg 3 — land this run's bookkeeping on main (these paths only, never force)
        done = land_bookkeeping(STUDIO, live)
        if done is not None and done.status == 'committed':
            # A shared primary pushes directly and never rebases; the job's own clone recovers a lost race.
            # Both rules, and why, are in push_bookkeeping.
            print(push_bookkeeping(STUDIO))
        else:
            print('commit: nothing to land (clean or refused)')

        print('; '.join(notes))
        return 0
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


USAGE = 'usage: tropo-fleet-ops-night.py [STUDIO_DIR]   (or set TROPO_NIGHT_STUDIO); takes no options'


def argv_refusal(argv):
    """The exit code and message for an argument that is an option, else None.

    argv[1] is a Studio path, so `--help` used to be taken for one: the 2026-09-29 run of it
    created a folder named `--help` at the Studio root (vault/studio-ops/logs and an
    event-writer seed inside it) and the commit backstop landed that folder. The import-time
    STUDIO stays tolerant (tests load this module under a runner's own argv); only the
    command line is refused, before anything is written."""
    if len(argv) > 1 and argv[1].startswith('-'):
        return (0, USAGE) if argv[1] in ('-h', '--help') else (2, 'unknown option %r; %s' % (argv[1], USAGE))
    return None


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
