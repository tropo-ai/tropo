"""Generation authority and local serialization shared by lifecycle callers."""
import json
import os
import re
import hashlib
import tempfile
from pathlib import Path
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    fcntl = None
from . import boot_reads

class TargetError(ValueError):
    pass

def rows(path):
    if not path.is_file():
        return []
    try:
        # Split at "\n" only (task f015f9f14609): str.splitlines() also breaks at U+2028, U+2029 and U+0085,
        # which a writer with ensure_ascii=False leaves raw inside a JSON string, and the row was cut in two.
        return [json.loads(s) for s in path.read_text().split('\n') if s.strip()]
    except (ValueError, OSError) as exc:
        raise TargetError(f'invalid journal {path}: {exc}') from exc

@contextmanager
def file_lock(path):
    if fcntl is None:
        raise TargetError("lifecycle serialization unavailable on this host")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def lifecycle_lock(root, agent):
    if not re.fullmatch(r'[a-z][a-z0-9_-]*', agent):
        raise TargetError('invalid agent slug')
    return file_lock(Path(root) / '.tropo/flags/lifecycle-locks' / (agent + '.lock'))


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def observed_journal(root, payload=None, agent=None):
    """`(session, home)` for this session's observed journal, or None when unobserved.

    `root` is the caller's work root; `home` is the folder the session hook
    observed, where the receipt journal lives. They are the same folder for the
    resident agent and differ for a co-resident agent booted in its
    `.crew/<slug>` clone (`boot_reads.same_studio`; task f015eb7acf96). With an
    `agent` the clone must be that agent's own, so one agent's clone can never
    read or write another's binding.
    """
    root = Path(root).resolve()
    if payload is not None:
        if not payload:
            return None
        if payload.get('hook_event_name') != 'PreCompact' or payload.get('agent_id') or payload.get('subagent_id'):
            raise TargetError('unsupported hook context; use --generation GEN --activation-run PATH')
        session, cwd = payload.get('session_id'), payload.get('cwd')
        if not session or not cwd:
            raise TargetError('missing observed hook session/root')
        expected_session = os.environ.get('TROPO_BOOT_READ_SESSION_ID')
        if expected_session and expected_session != session:
            raise TargetError('hook session mismatch')
        home = Path(os.environ.get('TROPO_BOOT_READ_ROOT') or cwd).resolve()
        try:
            Path(cwd).resolve().relative_to(home)
        except ValueError as exc:
            raise TargetError('hook root mismatch') from exc
        if not boot_reads.same_studio(home, root, agent):
            raise TargetError('hook root mismatch')
    else:
        session = os.environ.get('TROPO_BOOT_READ_SESSION_ID')
        if not session:
            return None
        if os.environ.get('TROPO_BOOT_READ_HARNESS') != 'claude':
            raise TargetError('unsupported or mismatched observed session/root')
        try:
            home = boot_reads.observed_home(root, agent)
        except ValueError as exc:
            raise TargetError('unsupported or mismatched observed session/root') from exc
    data = rows(boot_reads.receipt_path(home, session))
    if not data or any(r.get('session_id') != session or r.get('root') != str(home) or r.get('schema') != boot_reads.SCHEMA for r in data):
        raise TargetError('missing or mismatched SessionStart journal')
    if not any(r.get('kind') == 'session_start' for r in data):
        raise TargetError('missing SessionStart evidence')
    return session, home


def observed_session(root, payload=None, agent=None):
    found = observed_journal(root, payload, agent)
    return found[0] if found else None


def binding(root, payload=None, agent=None):
    found = observed_journal(root, payload, agent)
    if not found:
        return None
    session, home = found
    bound = [r for r in rows(boot_reads.receipt_path(home, session)) if r.get('kind') == 'generation_binding']
    identities = {(r.get('agent'), r.get('generation'), r.get('activation_run'), r.get('run_identity_hash'), r.get('work_root')) for r in bound}
    if len(identities) > 1:
        raise TargetError('conflicting generation bindings')
    if not bound:
        return None
    row = bound[0]
    slug = row.get('agent')
    if not isinstance(slug, str) or not re.fullmatch(r'[a-z][a-z0-9_-]*', slug):
        raise TargetError('invalid bound agent')
    if agent and agent != slug:
        raise TargetError('explicit target conflicts with observed session binding')
    if 'work_root' in row and (not isinstance(row['work_root'], str) or
                               not Path(row['work_root']).is_absolute()):
        raise TargetError('invalid bound work root')
    work = Path(row.get('work_root') or home).resolve()
    if Path(root).resolve() not in (home, work):
        raise TargetError('caller root conflicts with observed session binding')
    if not boot_reads.same_studio(home, work, slug):
        raise TargetError('bound work root mismatch')
    # A legacy clone binding has no root authority. Never infer it from the
    # slug, a resident marker, or an old read window. Primary rows stay valid.
    if not row.get('work_root') and (Path(root).resolve() != home or any(
            r.get('kind') == 'begin' and r.get('work_root') and
            Path(r['work_root']).resolve() != home
            for r in rows(boot_reads.receipt_path(home, session)))):
        raise TargetError('clone binding missing work root; explicit target required')
    return row


def native_work_root(root, payload=None, agent=None):
    """Validate the native launch journal before routing any lifecycle reads.

    Only native PreCompact uses this indirection. Other callers already name
    their working root and must agree with the immutable binding.
    """
    root = Path(root).resolve()
    bound = binding(root, payload, agent)
    return Path(bound.get('work_root') or root).resolve() if bound else root


def _run_rows(path):
    """`rows`, plus the shape `activation` reads: every row is a JSON object."""
    data = rows(path)
    if not all(isinstance(r, dict) for r in data):
        cause = ValueError('a row is not a JSON object')
        raise TargetError(f'invalid journal {path}: {cause}') from cause
    return data


def _may_hold_run(names, agent, generation):
    """Whether a playbook-runs folder with one of these names could hold this target's run.

    Only names are read, so an unreadable journal can still be ruled out. Every run
    `activation` accepted in the 2026-09-17 census of playbook-runs/ (131 of 131) sat in
    a folder named agent-activation-<agent>-<generation>-<date>, the generation's case
    varying, so no other name holds this target's run. Without a string target, nothing
    is ruled out.
    """
    if not (isinstance(agent, str) and agent and isinstance(generation, str) and generation):
        return True
    stem = f'agent-activation-{agent}-{generation}'.lower()
    return any(n.lower() == stem or n.lower().startswith(stem + '-') for n in names)


def activation(root, agent, generation, run=None, completed=True):
    """The one activation run for `agent` `generation`; otherwise TargetError.

    A named `run` is read strictly. Discovery reads every journal under playbook-runs/;
    one that cannot be read or parsed still refuses when its folder could hold this
    target's run (`_may_hold_run`). Any other is skipped and named, under
    `skipped_journals` in the result and in a refusal, so one unrelated legacy journal
    cannot break discovery for every agent (task f0156977c6a0). Ambiguity still refuses.
    """
    root = Path(root).resolve()
    if run:
        p = (root / run).resolve()
        try:
            p.relative_to(root / 'playbook-runs')
        except ValueError as exc:
            raise TargetError('activation run must remain within this Studio playbook-runs') from exc
        candidates = [p]
    else:
        candidates = sorted((root / 'playbook-runs').glob('*'))
    matches, refused, skipped = [], [], []
    for entry in candidates:
        p = entry.resolve()
        try:
            p.relative_to(root / 'playbook-runs')
            (p / 'run.jsonl').resolve().relative_to(p)
        except ValueError:
            if run:
                raise TargetError('activation run escapes this Studio')
            continue
        try:
            data = _run_rows(p / 'run.jsonl')
        except TargetError as exc:
            if run:
                raise
            if _may_hold_run((entry.name, p.name), agent, generation):
                refused.append(str(exc))
            else:
                skipped.append(dict(path=(p / 'run.jsonl').relative_to(root).as_posix(),
                                    reason=str(exc.__cause__ or exc)))
            continue
        created = [r for r in data if r.get('event') == 'run_created']
        opened = [r for r in data if r.get('event') == 'activation_entry_opened']
        if len(created) != 1:
            continue
        c = created[0]
        if not c.get('run_uid') or c.get('agent') != agent or c.get('generation') != generation:
            continue
        if c.get('vault_root') and Path(c['vault_root']).resolve() != root:
            continue
        if not any(r.get('generation') == generation for r in opened):
            continue
        complete = any('Active' in str(r.get('milestone', '')) for r in data) and any(r.get('run_status') == 'complete' for r in data)
        matches.append(dict(path=str(p.relative_to(root)), run_uid=c.get('run_uid'), run_identity_hash=hashlib.sha256(json.dumps(c, sort_keys=True, separators=(',', ':')).encode()).hexdigest(), complete=complete))
    note = ''
    if skipped:
        note = (f'; skipped unreadable journals not named for {agent} {generation}: '
                + ', '.join(s['path'] for s in skipped))
    if refused:
        raise TargetError(refused[0] + note)
    if len(matches) != 1:
        raise TargetError(f'activation run missing, mismatched or ambiguous for {agent} {generation}; supply --activation-run PATH{note}')
    if completed and not matches[0]['complete']:
        raise TargetError(f'incomplete boot for {agent} {generation}; finish its existing activation; never run born')
    if skipped:
        matches[0]['skipped_journals'] = skipped
    return matches[0]


def resolve(root, agent=None, generation=None, run=None, *, recovery=False, completed=True, payload=None, allow_retired=False, use_binding=True):
    root = Path(root).resolve()
    bound = binding(root, payload, agent) if use_binding else None
    if bound:
        if Path(bound.get('work_root') or root).resolve() != root:
            raise TargetError('caller root conflicts with observed session binding')
        if agent and agent != bound['agent'] or generation and generation != bound['generation']:
            raise TargetError('explicit target conflicts with observed session binding')
        agent, generation = bound['agent'], bound['generation']
        if run and (root / run).resolve() != (root / bound['activation_run']).resolve():
            raise TargetError('explicit run conflicts with observed session binding')
        run = bound['activation_run']
    if not agent or not re.fullmatch(r'[a-z][a-z0-9_-]*', agent):
        raise TargetError('target needed: --agent SLUG --generation GEN --activation-run PATH')
    data = rows(root / 'agents' / agent / 'lineage.jsonl')
    births = [r for r in data if r.get('t') == 'born']
    available = list(dict.fromkeys(r.get('gen') for r in births))
    if not generation:
        raise TargetError(f'target needed: --generation GEN; available generations: {", ".join(available)}; latest is context only')
    if not re.fullmatch(r"[A-Za-z]+[0-9]+", generation):
        raise TargetError("invalid generation; use the issued generation label")
    matching = [r for r in births if r.get('gen') == generation]
    if not matching:
        raise TargetError(f'no recorded birth for {agent} {generation}; available: {available}')
    closes = [r for r in data if r.get('t') == 'retired' and r.get('gen') == generation]
    identity = dict(matching[-1], retired=bool(closes), retirement=closes[0] if closes else None,
                    latest_generation=available[-1], identity_basis='observed-session-binding' if bound else 'explicit-target')
    if identity['retired'] and not allow_retired:
        raise TargetError(f'{agent} {generation} is RETIRED; inspection only; no live re-anchor')
    if recovery or bound:
        identity['activation_run'] = activation(root, agent, generation, run, completed)
        if bound and bound.get('run_identity_hash') != identity['activation_run']['run_identity_hash']:
            raise TargetError('expired or changed activation binding')
    identity['agent'] = agent
    return identity


def bind(root, agent, generation, run):
    if not generation or not run:
        raise TargetError("binding needs explicit --generation GEN --activation-run PATH")
    found = observed_journal(root, agent=agent)
    if not found:
        import shlex
        command = shlex.join(['python3', str(Path(root).resolve() / 'vault/tools/tropo-compact-continue.py'),
            '--studio', str(Path(root).resolve()), '--agent', agent, '--generation', generation,
            '--activation-run', str(run)])
        raise TargetError('automatic binding unavailable: this harness has no observed session; '
            'explicit target flags cannot create one. Continue with the supplied target, '
            'without requesting session binding: ' + command)
    session, home = found
    with lifecycle_lock(root, agent):
        target = resolve(root, agent, generation, run, recovery=True, completed=False)
        a = target['activation_run']
        fields = dict(agent=agent, generation=generation, activation_run=a['path'], run_identity_hash=a['run_identity_hash'])
        if Path(root).resolve() != home:
            fields['work_root'] = str(Path(root).resolve())
        try:
            boot_reads.bind_generation(home, session, fields)
        except ValueError as exc:
            raise TargetError(str(exc)) from exc
        return dict(status='bound', identity_basis='observed-session-binding', **fields)
