"""Warn-safe, content-free Claude Read observations for one activation window."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
try:
    import fcntl
except ImportError:  # Windows: honest degradation until a locking backend is supplied.
    fcntl = None
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
from .boot_identity import find_activation_file, parse_frontmatter, extract_section, governed_record

SCHEMA = 1
MARKER = re.compile(r'<!--\s*tropo-boot-read\s+(\{.*?\})\s*-->')
# Studio-wide default declared reads for agent mode (task f015f15fbdd4): the
# markers the established-agent fast-path carries beside its own read steps, so
# the procedure and the list it is measured against are one file. Same marker
# grammar as a §Boot-Extension; `{slug}` / `{agent_uid}` fill per agent.
DEFAULT_DECLARATIONS = '.tropo/boot-fast-path.md'

# The harness names `--harness` takes (f015ab311beb). Only `claude` is observable; codex, gemini and
# unknown are real answers that report "not observable in this harness". A value outside this list is
# a typo, not a harness, and says so instead of borrowing the unobservable words: an agent that
# follows "relay the diagnostic" exactly used to lose its read report to a spelling. `claude-code`,
# the product's own name, is an alias of `claude`.
HARNESS_UNOBSERVABLE = ('codex', 'gemini', 'unknown')
HARNESS_ACCEPTED = ('claude',) + HARNESS_UNOBSERVABLE
HARNESS_ALIASES = {'claude-code': 'claude'}


class UnknownHarness(ValueError):
    """--harness named something that is not a harness: a misuse (exit 2), not an unobservable harness."""


def resolve_harness(value):
    """The canonical harness name for a --harness value.

    Absent is an ordinary unobservable diagnostic (ValueError, exit 0) that says what to pass; a value
    that is not a harness raises UnknownHarness naming it and the accepted values."""
    name = (value or '').strip().lower()
    if not name:
        raise ValueError('no harness named: pass --harness ' + '|'.join(HARNESS_ACCEPTED) +
                         ' (or set TROPO_BOOT_READ_HARNESS)')
    name = HARNESS_ALIASES.get(name, name)
    if name not in HARNESS_ACCEPTED:
        raise UnknownHarness('unknown harness %r: accepted values are %s (claude-code is an alias of claude)'
                             % (value, ', '.join(HARNESS_ACCEPTED)))
    return name

# Two independent claims, deliberately not collapsed. A read is OBSERVED when a
# successful in-window Read row carries the file's current content version; line
# COVERAGE is the weaker, separate claim about which lines that row proved. Native
# harnesses that return no line block leave coverage unknown, and unknown coverage
# of an observed read is not a missing read. Counted by identity, never by prose.
STATUS_FULL = 'done (full Read observed)'
STATUS_PARTIAL = 'observed (partial line coverage)'
STATUS_UNKNOWN = 'observed (line coverage unknown)'
STATUS_CHANGED = 'changed since observed'
STATUS_SKIPPED = 'skipped (no successful Read observed)'
STATUS_NOT_APPLICABLE = 'not applicable'
OBSERVED_STATUSES = (STATUS_FULL, STATUS_PARTIAL, STATUS_UNKNOWN)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relative(root, path):
    p = Path(path)
    p = (root / p).resolve() if not p.is_absolute() else p.resolve()
    return p.relative_to(root).as_posix()


def receipt_path(root, session):
    return root / '.tropo/flags' / ('boot-read-receipt-' + digest(session.encode()) + '.jsonl')


def git_origin(root):
    """The folder's `origin` URL, or '' when it has none (not a repo, no remote, no git)."""
    try:
        out = subprocess.run(['git', '-C', str(root), 'remote', 'get-url', 'origin'],
                             capture_output=True, text=True, timeout=10,
                             env={k: v for k, v in os.environ.items() if not k.startswith('GIT_')})
    except (OSError, subprocess.SubprocessError):
        return ''
    return out.stdout.strip() if out.returncode == 0 else ''


def same_studio(observed_root, work_root, agent=None):
    """Is `work_root` the observed Studio, or that Studio's own `.crew/<slug>` clone?

    ONE-AGENT-ONE-CLONE (WAKE-DISCIPLINE d2bb4dda v1.2.0): the folder the human
    launches from is the resident's live tree, and every other co-resident agent
    works in `<parent>/.crew/<slug>`, a reference clone on `main`. The session
    hook runs in the launch folder, so it observes THAT root; the agent's own
    tools resolve THEIR root, the clone. Until 2026-09-13 every observer-backed
    reader compared the two with plain equality and refused, so a clone boot got
    no read window and no session binding, and — once retirement read the same
    binding — a clone retire refused too (task f015eb7acf96; three Talos boots
    and one retire paid it). This is the one predicate both readers now ask.

    Admitted: the observed root itself; or a folder whose parent is named
    `.crew` and sits beside the observed root's parent, whose `origin` is the
    observed root's `origin`, and — when an agent is named — whose folder name
    is that agent's slug, so one agent's clone can never bind another's
    generation. Nothing else: not a foreign clone, not a sibling folder, not a
    subfolder.
    """
    observed = Path(observed_root).resolve()
    work = Path(work_root).resolve()
    if observed == work:
        return True
    if work.parent.name != '.crew' or work.parent.parent != observed.parent:
        return False
    if agent is not None and work.name != agent:
        return False
    origin = git_origin(work)
    return bool(origin) and origin == git_origin(observed)


def observed_home(root, agent=None):
    """The folder the session hook observed — where this session's journal lives.

    `root` is the caller's work root. With no hook environment the work root is
    its own home (the scratch and pre-hook cases). With one, the home is the
    hook's root, and the work root must be that Studio or its `.crew/<slug>`
    clone (`same_studio`); anything else is not this session's Studio and is
    refused with the same words as before.
    """
    root = Path(root).resolve()
    env_root = os.environ.get('TROPO_BOOT_READ_ROOT')
    if not env_root:
        return root
    home = Path(env_root).resolve()
    if not same_studio(home, root, agent):
        raise ValueError('root differs from hook environment')
    return home


@contextmanager
def journal(root, session, receipt=None):
    if fcntl is None:
        raise ValueError('read observation unavailable: no supported serialization backend')
    path = receipt_path(root, session)
    path.resolve().relative_to(root)
    if receipt and Path(receipt).resolve() != path.resolve():
        raise ValueError('receipt does not match session/root')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        rows = [json.loads(line) for line in f if line.strip()]
        if any(not isinstance(r, dict) or r.get('schema') != SCHEMA or
               r.get('session_id') != session or r.get('root') != str(root) for r in rows):
            raise ValueError('malformed or mismatched receipt')
        def append(kind, **fields):
            row = dict(schema=SCHEMA, kind=kind, session_id=session, root=str(root),
                       at=datetime.now(timezone.utc).isoformat(), **fields)
            f.seek(0, 2)
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
            rows.append(row)
        yield rows, append


def bind_generation(root, session, fields):
    """Append one immutable issued-generation binding; read windows ignore it."""
    with journal(root, session) as (data, append):
        if not any(r.get('kind') == 'session_start' for r in data):
            raise ValueError('missing SessionStart evidence')
        previous = [r for r in data if r.get('kind') == 'generation_binding']
        if previous:
            if any(any(r.get(k) != fields.get(k) for k in
                       ('agent', 'generation', 'activation_run', 'run_identity_hash', 'work_root'))
                   for r in previous):
                raise ValueError('conflicting generation binding; not overwritten')
            return False
        append('generation_binding', **fields)
        return True


def bound_agent(home, session):
    """`(agent slug, "")` for the agent this session is bound to, or `(None, why)`: a READ of the session's receipt journal that never
    raises, for a caller that must not fail (the SessionStart hook's bus line, f015a942a108 and f0152a0497c4).

    Only a `generation_binding` row of THIS session counts. A journal that does not exist yet is a first startup, before any boot; one with
    a start and no binding is a session no agent has claimed; two different agents bound is a conflict, which is named and not guessed at.
    The slug must look like a slug, so a torn or hostile row can never put a path or a command into the line that is printed.
    """
    try:
        path = receipt_path(Path(home).resolve(), str(session))
        text = path.read_text(encoding='utf-8')
    except (OSError, ValueError):
        return None, 'this session has no receipt journal yet (a first startup, before any boot)'
    bound, seen_any = set(), False
    # Split at \\n ONLY, as lifecycle_target.rows does (task f015f9f14609): the writer keeps non-ASCII raw, and splitlines() cuts a row at
    # a U+2028 inside a field. One hostile line costs only itself, even a nesting that overflows the parser's stack.
    for line in text.split('\n'):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get('session_id') != session:
            continue
        seen_any = True
        if row.get('kind') == 'generation_binding':
            slug = row.get('agent')
            bound.add(slug if isinstance(slug, str) and re.fullmatch(r'[a-z][a-z0-9_.-]*', slug) else None)
    if not seen_any:
        return None, 'this session has no readable receipt of its own'
    if not bound:
        return None, 'this session is not bound to an agent yet'
    if len(bound) > 1 or None in bound:
        return None, 'this session has conflicting or unusable bindings'
    return next(iter(bound)), ''


def active_window(rows):
    active = None
    for row in rows:
        if row['kind'] == 'begin':
            active = row
        elif row['kind'] == 'reported' and active and row.get('window_id') == active.get('window_id'):
            active = None
    return active


def default_declarations(root, values):
    """The Studio-wide default reads, from the markers in DEFAULT_DECLARATIONS.

    Returns (section, items); (None, []) when the file is absent or carries no
    markers. Markers are read from the body (frontmatter excluded, so a
    fingerprint regeneration never invalidates an open window); the body is
    what the window binds. `{slug}` / `{agent_uid}` in a path are filled from
    `values`; a declaration whose placeholder has no value is dropped for this
    agent, never guessed.
    """
    path = root / DEFAULT_DECLARATIONS
    if not path.is_file():
        return None, []
    text = path.read_text(encoding='utf-8')
    if text.startswith('---\n') and '\n---\n' in text[4:]:
        text = text[4:].split('\n---\n', 1)[1]
    section = (DEFAULT_DECLARATIONS, text)
    items = []
    for m in MARKER.finditer(text):
        item = json.loads(m.group(1))
        if not isinstance(item, dict) or not isinstance(item.get('path'), str):
            raise ValueError('invalid declaration in ' + DEFAULT_DECLARATIONS)
        names = re.findall(r'\{(\w+)\}', item['path'])
        if any(not values.get(n) for n in names):
            continue
        item['path'] = re.sub(r'\{(\w+)\}', lambda n: values[n.group(1)], item['path'])
        items.append(item)
    return (section, items) if items else (None, [])


def manifest_for(root, manifest=None, agent=None):
    defaults_section, defaults = None, []
    if manifest:
        path = root / relative(root, manifest)
    else:
        if not agent or not re.fullmatch(r'[a-zA-Z0-9_-]+', agent):
            raise ValueError('missing or invalid agent resolution')
        activation = find_activation_file(root, agent)
        if not activation:
            raise ValueError('no activation file for ' + agent + ' (looked in agents/' + agent + '/)')
        fm = parse_frontmatter(activation.read_text())
        # The entry and the charter are found by uid, whatever they are called (v1.106 item 7,
        # task f01566e2bc2a). Two files claiming one uid raise, naming both: a boot list is
        # never taken from a file chosen by guess.
        def record(uid, home):
            path, _rel, problem = governed_record(root, uid, home)
            if problem:
                raise ValueError(problem)
            return path

        candidates = []
        if fm.get('agent_uid'):
            candidates.append(record(fm['agent_uid'], 'vault/agents'))
        if fm.get('charter_file'):
            candidates.append(root / relative(root, fm['charter_file']))
        if fm.get('charter_uid'):
            candidates.append(record(fm['charter_uid'], 'vault/files'))
        candidates.append(root / 'agents' / agent / 'agent-boot.extension.md')
        path = next((p for p in candidates if p.is_file() and
                     extract_section(p.read_text(), ('boot-extension',))), None)
        # Agent mode: the Studio-wide defaults apply to every agent; the agent's
        # own §Boot-Extension adds to them and wins where both name one path.
        defaults_section, defaults = default_declarations(
            root, dict(slug=agent, agent_uid=fm.get('agent_uid')))
        if not path and not defaults:
            raise ValueError('no Boot-Extension resolved for ' + agent + ' (looked in ' +
                             ', '.join(relative(root, p) for p in candidates) + ') and no default '
                             'declarations in ' + DEFAULT_DECLARATIONS)
    section = None
    if path:
        section = extract_section(path.read_text(encoding='utf-8'), ('boot-extension', 'boot protocol'))
        if not section and not defaults:
            raise ValueError('manifest ' + relative(root, path) + ' has no Boot Protocol or Boot-Extension')
    own = [json.loads(m.group(1)) for m in MARKER.finditer(section[1])] if section else []
    if not own and not defaults:
        where = relative(root, path)
        raise ValueError('manifest has no declared reads: ' + where + ' carries no '
                         '<!-- tropo-boot-read {...} --> markers in its Boot-Extension/Boot Protocol' +
                         ('' if manifest else ' and ' + DEFAULT_DECLARATIONS + ' carries none either') +
                         '; declare Studio-wide reads as markers beside the read steps in ' +
                         DEFAULT_DECLARATIONS + ' (then regenerate its self_fingerprint) or '
                         'agent-specific reads in ' + where)
    for item in own + defaults:
        if not isinstance(item, dict) or not item.get('id'):
            raise ValueError('invalid or duplicate declaration')
        if item.get('applicability') not in ('required', 'if-present'):
            raise ValueError('unknown declaration applicability')
        item['path'] = relative(root, item['path'])
    by_path = {item['path']: item for item in own}
    items = [by_path.pop(d['path'], d) for d in defaults] + [i for i in own if i['path'] in by_path]
    seen = set()
    for item in items:
        if item['id'] in seen:
            raise ValueError('invalid or duplicate declaration')
        seen.add(item['id'])
    # Birth synchronizes lifecycle frontmatter after begin. Bind the authored
    # boot instructions, not unrelated mutable metadata or other entry sections.
    # A changed declaration/instruction within this section still invalidates it.
    bound = [s for s in (section, defaults_section if defaults else None) if s]
    section_version = digest(('\n'.join('\n'.join(s) for s in bound)).encode('utf-8'))
    binding = dict(manifest=relative(root, path) if path else DEFAULT_DECLARATIONS,
                   manifest_digest=section_version, agent=agent)
    if defaults:
        binding['defaults'] = DEFAULT_DECLARATIONS
    return binding, items


def coverage(path, response):
    """Accept only Claude's text-file envelope and byte-equivalent line ranges.

    Request offset/limit alone never contributes evidence. Unknown native shapes
    deliberately remain unknown until a real-harness acceptance walk validates them.
    """
    raw = path.read_bytes()
    version = digest(raw)
    result = dict(version=version, coverage='unknown', ranges=[])
    if not isinstance(response, dict) or response.get('type') != 'text':
        return result
    file = response.get('file')
    if not isinstance(file, dict) or not isinstance(file.get('content'), str):
        return result
    if any(response.get(k) or file.get(k) for k in ('truncated', 'is_truncated', 'error', 'is_error')):
        return result
    text = raw.decode('utf-8')
    lines = text.splitlines(keepends=True)
    start, count, total = (file.get(k) for k in ('startLine', 'numLines', 'totalLines'))
    if any(type(n) is not int for n in (start, count, total)):
        return result
    if total != len(lines) or start < 1 or count < 0 or start - 1 + count > total:
        return result
    expected = ''.join(lines[start - 1:start - 1 + count])
    # Native readers may omit the final newline from the returned range.
    if file['content'] not in (expected, expected.removesuffix('\n')):
        return result
    result.update(coverage='verified', ranges=[[start, start + count - 1]], total_lines=total)
    return result


def observe(verb, payload, root):
    if not isinstance(payload, dict) or payload.get('agent_id') or payload.get('subagent_id'):
        raise ValueError('execution context not independently observable')
    session = payload.get('session_id')
    if not isinstance(session, str) or not session.strip():
        raise ValueError('no harness session identity')
    if not isinstance(payload.get('cwd'), str) or not payload['cwd'].strip():
        raise ValueError('no explicit harness working directory')
    cwd = Path(payload['cwd']).resolve()
    cwd.relative_to(root)
    expected = 'SessionStart' if verb == 'session-start' else 'PostToolUse'
    if payload.get('hook_event_name') != expected:
        raise ValueError('unexpected native hook event')
    with journal(root, session) as (rows, append):
        if verb == 'session-start':
            append('session_start', source=payload.get('source'))
            env = os.environ.get('CLAUDE_ENV_FILE')
            if env:
                with open(env, 'a', encoding='utf-8') as f:
                    for key, value in [('TROPO_BOOT_READ_SESSION_ID', session),
                                       ('TROPO_BOOT_READ_ROOT', str(root)), ('TROPO_BOOT_READ_HARNESS', 'claude')]:
                        f.write('export ' + key + '=' + shlex.quote(value) + '\n')
            return 'Claude read observer session bound'
        if not any(r['kind'] == 'session_start' for r in rows):
            raise ValueError('missing SessionStart marker')
        if payload.get('tool_name') != 'Read' or payload.get('is_error') or payload.get('error'):
            raise ValueError('not a successful Read')
        response = payload.get('tool_response')
        if isinstance(response, dict) and (response.get('is_error') or response.get('error')):
            raise ValueError('failed Read response')
        inp = payload.get('tool_input', {})
        path = inp.get('file_path')
        if not isinstance(path, str):
            raise ValueError('missing Read file_path')
        active = active_window(rows)
        # A window begun from a `.crew/<slug>` clone names its work root; the
        # Reads that window declares are that clone's files, so they are made
        # relative to it, not to the launch folder the hook runs in. A window
        # begun from the observed root itself, and every read outside a window,
        # resolves against the root exactly as before.
        base = Path(active['work_root']).resolve() if active and active.get('work_root') else root
        rel = relative(base, cwd / path)
        append('read', path=rel, window_id=active['window_id'] if active else None,
               tool_use_id=payload.get('tool_use_id'), offset=inp.get('offset'), limit=inp.get('limit'),
               **coverage(base / rel, response))
    return 'Read observation recorded'


def report(args):
    root = Path(args.vault_root).resolve()
    harness = resolve_harness(args.harness or os.environ.get('TROPO_BOOT_READ_HARNESS'))
    if harness != 'claude':
        raise ValueError('not observable in this harness')
    session = args.session_id or os.environ.get('TROPO_BOOT_READ_SESSION_ID')
    if not session:
        raise ValueError('no harness session identity')
    env_session = os.environ.get('TROPO_BOOT_READ_SESSION_ID')
    if env_session and session != env_session:
        raise ValueError('session differs from hook environment')
    # The journal lives where the hook observed (the launch folder); the manifest
    # and the declared files are read at the work root, which may be that
    # folder's `.crew/<slug>` clone (`same_studio`). A begin from a clone records
    # its work root on the window so the Read observer resolves paths against it.
    home = observed_home(root, args.agent)
    binding, items = manifest_for(root, args.manifest, args.agent)
    if home != root:
        binding = dict(binding, work_root=str(root))
    with journal(home, session, args.receipt) as (rows, append):
        if not any(r['kind'] == 'session_start' for r in rows):
            raise ValueError('missing SessionStart marker')
        if args.begin:
            token = secrets.token_hex(24)
            append('begin', window_id=token, **binding)
            return dict(status='begun', window_id=token, summary=token)
        token = args.window_id
        if not token:
            raise ValueError('this boot not observable: no begin token')
        if args.audit:
            snapshots = [r for r in rows if r['kind'] == 'reported' and r.get('window_id') == token
                         and all(r.get(k) == v for k, v in binding.items())]
            if not snapshots:
                raise ValueError('no matching historical report')
            result = dict(snapshots[-1]['result'])
            result['summary'] = 'Historical audit (not a current greeting): ' + result['summary']
            return result
        active = active_window(rows)
        if not active or active.get('window_id') != token or any(active.get(k) != v for k, v in binding.items()):
            raise ValueError('absent, closed, superseded or mismatched activation window')
        window_reads = [r for r in rows[rows.index(active) + 1:] if r['kind'] == 'read' and r.get('window_id') == token]
        results = []
        for item in items:
            path = root / item['path']
            status = STATUS_SKIPPED
            if item['applicability'] == 'if-present' and not path.exists():
                status = STATUS_NOT_APPLICABLE
            elif path.is_file():
                raw = path.read_bytes()
                reads = [r for r in window_reads if r.get('path') == item['path']]
                same = [r for r in reads if r.get('version') == digest(raw)]
                covered = set()
                total = len(raw.decode('utf-8').splitlines(keepends=True))
                verified = False
                for row in same:
                    if row.get('coverage') == 'verified' and row.get('total_lines') == total:
                        ranges = row.get('ranges')
                        if not isinstance(ranges, list):
                            raise ValueError('malformed coverage ranges')
                        for first, last in ranges:
                            if type(first) is not int or type(last) is not int or not (1 <= first <= total + 1) or not (first - 1 <= last <= total):
                                raise ValueError('malformed coverage range')
                            covered.update(range(first, last + 1))
                            verified = True
                if verified and len(covered) == total:
                    status = STATUS_FULL
                elif same:
                    status = STATUS_PARTIAL if covered else STATUS_UNKNOWN
                elif reads:
                    status = STATUS_CHANGED
            results.append(dict(item, status=status))
        observed = sum(r['status'] in OBSERVED_STATUSES for r in results)
        done = sum(r['status'] == STATUS_FULL for r in results)
        partial = sum(r['status'] == STATUS_PARTIAL for r in results)
        unknown = sum(r['status'] == STATUS_UNKNOWN for r in results)
        due = sum(r['status'] != STATUS_NOT_APPLICABLE for r in results)
        # The headline counts observed reads; line coverage is reported beside it,
        # unknown where it is unknown, never silently folded into either number.
        lines = '; '.join(f'{label} for {n}' for n, label in
                          ((done, 'full line coverage verified'), (partial, 'partial line coverage'),
                           (unknown, 'line coverage unknown')) if n)
        result = dict(status='observed', observed=observed, done=done, partial=partial,
                      coverage_unknown=unknown, due=due, items=results,
                      summary=('NOTHING OBSERVED: ' if due and not observed else '') +
                              f'{observed}/{due} declared file reads observed in this Claude session '
                              'and activation window' + ('; ' + lines if lines else ''))
        append('reported', window_id=token, result=result, **binding)
        return result


def report_main(default_root):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vault-root', default=str(default_root))
    select = p.add_mutually_exclusive_group(required=True)
    select.add_argument('--manifest')
    select.add_argument('--agent')
    for name in ('session-id', 'receipt', 'harness', 'window-id'):
        p.add_argument('--' + name)
    p.add_argument('--begin', action='store_true')
    p.add_argument('--audit', action='store_true')
    p.add_argument('--json', action='store_true')
    p.add_argument('--generation', help='explicit issued target for current orient delivery')
    args = p.parse_args()
    try:
        if args.begin and (args.audit or args.window_id):
            raise ValueError('begin cannot consume an existing window')
        result = report(args)
    except UnknownHarness as exc:
        # A misuse, like an argparse usage error: name it on stderr and exit 2. It is never the
        # unobservable diagnostic, which is what a real harness that cannot be observed gets.
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        result = dict(status='unobservable', summary=str(exc))
    if args.agent and not args.begin and not args.audit:
        # The closing report runs INSIDE the boot it reports on, before the
        # Agent Active milestone exists, so it resolves the run with
        # completed=False and states the run's actual milestone state instead
        # of a verdict on completion. lifecycle_target's meaning of a complete
        # boot is unchanged for every other reader (task f015f15fbdd4).
        try:
            from lib.orient_boot_current import ensure_boot_delivery
            result['orient_delivery'] = ensure_boot_delivery(Path(args.vault_root), args.agent, args.generation,
                                                             completed=False)
        except Exception as error:
            # The same shape ensure_boot_delivery returns, rerun included (C4 f01591b39b87 AC1).
            result['orient_delivery'] = dict(
                status='unavailable', reason=str(error),
                rerun=(f'python3 vault/tools/tropo-orient.py --boot --as {args.agent} '
                       f'--generation {args.generation or "<generation>"} --view'),
                recovery_attempted=False, observed_reads=False, use=None)
        result['boot_run'] = boot_run_state(Path(args.vault_root), args.agent, args.generation)
    if args.json:
        print(json.dumps(result))
    else:
        for row in result.get('items', []):
            print(row['id'] + ': ' + row['status'])
        print(result['summary'])
        if 'orient_delivery' in result:
            # The whole delivery result, as it is: it carries no packet since C4
            # f01591b39b87 (the report never builds one), so there is nothing to trim.
            # A human reads the state and, when not delivered, what moved or why, and
            # the rerun command. (The trimmer this replaces existed because the retired
            # recovery branch handed back a 23 MB packet on this line, f0159d1e5288.)
            print('Orient delivery: ' + json.dumps(result['orient_delivery']))
        if 'boot_run' in result:
            print('Boot run: ' + result['boot_run']['summary'])
    return 0


def boot_run_state(root, agent, generation=None):
    """The activation run's actual milestone state, read without judging completion.

    Warn-safe: every failure is a stated diagnostic, never an exception.
    """
    try:
        from lib import lifecycle_target
        run = None
        if generation and re.fullmatch(r'[a-z][a-z0-9_-]*', agent) and re.fullmatch(r'[A-Za-z]+[0-9]+', generation):
            # The fast-path names the run directory; look there first so one
            # unrelated malformed journal elsewhere in playbook-runs cannot hide it.
            named = sorted((Path(root).resolve() / 'playbook-runs').glob(f'agent-activation-{agent}-{generation}-*'))
            if len(named) == 1:
                run = str(named[0].relative_to(Path(root).resolve()))
        identity = lifecycle_target.resolve(root, agent, generation, run, completed=False,
                                            recovery=True, use_binding=not bool(generation))
        run = identity['activation_run']
        milestones = [r.get('milestone') for r in
                      lifecycle_target.rows(Path(root).resolve() / run['path'] / 'run.jsonl')
                      if r.get('event') == 'milestone_fired' and r.get('milestone')]
        latest = milestones[-1] if milestones else None
        summary = (f"{run['path']} ({identity['gen']}); latest milestone: {latest or 'none'}; " +
                   ('Agent Active written, run complete' if run['complete'] else
                    'Agent Active not yet written (expected: this report runs inside the boot, before it)'))
        return dict(status='resolved', path=run['path'], generation=identity['gen'], milestones=milestones,
                    latest_milestone=latest, complete=run['complete'], summary=summary)
    except Exception as error:
        return dict(status='unavailable', summary='unresolved: ' + str(error))


def observer_main(default_root):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('verb', choices=('session-start', 'post-read'))
    p.add_argument('--vault-root', default=str(default_root))
    args = p.parse_args()
    try:
        print(observe(args.verb, json.load(sys.stdin), Path(args.vault_root).resolve()))
    except Exception as exc:
        print('Read observer unavailable: ' + str(exc))
    return 0
