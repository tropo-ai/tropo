"""Current, generation-explicit boot and best-effort scoped endpoint inventories.

Operational inventories are create-only evidence, never canonical memory or Git
history. Failures cannot block lifecycle. Both endpoints cross current authority.
"""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
from datetime import datetime, timezone

from lib import boot_identity, lifecycle_target, memory_surfaces, index_surfaces
from lib import orient_context as oc, viewer_projection as vp, orient_usage
from lib.orient_stage_c import StudioBodyReader
from lib import pruning_contract as pc, segment, work_graph

SCHEMA = 'orient-boot-baseline/1'
SCOPE = 'visible-owned-open-work-and-declared-dependencies/1'
WORK_TYPES = ('task', 'project', 'dev-spec', 'design-brief', 'idea', 'bug')
_MODULES = {}


def _module(name):
    if name not in _MODULES:
        spec = importlib.util.spec_from_file_location('_boot_' + name.replace('-', '_'),
            Path(__file__).resolve().parents[1] / (name + '.py'))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        _MODULES[name] = mod
    return _MODULES[name]


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, default=str)


def _read(root, path):
    path = Path(path)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    path.relative_to(root)
    before = path.stat()
    raw = path.read_bytes()
    if (before.st_ino, before.st_size, before.st_mtime_ns) != tuple(
            getattr(path.stat(), key) for key in ('st_ino', 'st_size', 'st_mtime_ns')):
        raise ValueError('source changed during capture')
    return path, raw


_SCOPED_FIELDS = ('owner', 'status', 'state', 'refs', 'depends_on', 'member_of')
_SCOPED_LIST_FIELDS = ('refs', 'depends_on', 'member_of')


def _scoped_value(field, value):
    """One normal form for the index writer's and the strict source parser's values.

    The index stores `member_of:` (empty) as [] and an unquoted UID such as
    `22289459` as a string; the strict parser yields None and an int. Neither
    is a change, and "rebuild the composed index" cannot clear either.
    """
    if field in _SCOPED_LIST_FIELDS:
        if value is None or value == '':
            return []
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value]
        return [str(value)]
    return None if value is None else str(value)


def _skipped(diagnostics, uid, stage, error):
    """Name one record withheld from the inventory, with its reason.

    Warn-safe (deb77758): a record that fails to read, parse or resolve is a
    per-record diagnostic, never a refusal of every other record in scope.
    A skip that is not named here would be a silent gate.
    """
    diagnostics.append(f'record {uid} skipped at {stage}: {type(error).__name__}: {error}')


def principal_for(root, agent):
    activation = boot_identity.find_activation_file(root, agent)
    fm = boot_identity.parse_frontmatter(activation.read_text()) if activation else {}
    uid = fm.get('party_uid') or fm.get('principal_uid')
    if uid:
        return str(uid)
    for path in sorted((root / 'vault/agents').glob('*.md')):
        record = boot_identity.parse_frontmatter(path.read_text())
        if record.get('agent') == agent and record.get('party_uid'):
            return str(record['party_uid'])
    raise ValueError('agent principal unavailable; repair the existing agent identity')


def _scope_records(root, agent, principal, projection, viewer, include_uids=()):
    # Strict surfaces certify enumeration; current bodies are captured separately.
    all_rows = index_surfaces.load_index_records(root, include_archive=True,
        require_complete_union=True)
    manifest = index_surfaces.load_trusted_derivation_manifest(root)
    identities = [row['uid'] for name in ('00-index.jsonl','00-archive-index.jsonl')
                  for row in index_surfaces.read_jsonl_strict(root/'vault'/name)]
    if len(identities) != len(set(identities)):
        raise ValueError('conflicting source identities in current/archive indexes')
    owners = {agent, principal}
    for birth in lifecycle_target.rows(root/'agents'/agent/'lineage.jsonl'):
        if birth.get('t') == 'born':
            owners.update((agent+'-'+str(birth['gen']), agent+'-'+str(birth['gen']).lower()))
    by_uid = {row['uid']: row for row in all_rows}
    visible = set(oc._visible(projection, viewer, by_uid))
    rows = {uid: by_uid[uid] for uid in visible}
    # The index may not silently omit newly authored work for this agent.
    rebuild = _module('tropo-rebuild-index')
    known_paths = {path for kind, path, mode, digest in manifest if kind == 'source'}
    visible_segments = projection.visible_segments(viewer)
    if not visible_segments.ok:
        raise ValueError('current authority unavailable')
    for path in rebuild._canonical_source_paths_on_disk(root):
        relative = path.relative_to(root).as_posix()
        if relative not in known_paths and path.suffix == '.md':
            fm = boot_identity.parse_frontmatter(path.read_text())
            derived = segment.derive_segment({**fm, 'path':relative}, root)
            audience = projection._legacy_segment_aliases.get(derived, derived)
            if audience in visible_segments.value and fm.get('owner') in owners and fm.get('type') in WORK_TYPES:
                raise ValueError('new owned source is not indexed; run tropo-rebuild-index.py --apply')
    # Ownership/state are current source facts, not a stale index assignment.
    pointers = StudioBodyReader(root, root/'vault/files', rows)
    diagnostics = []
    for uid, row in tuple(rows.items()):
        if row.get('type') not in WORK_TYPES:
            continue
        try:
            path = pointers.source_path(uid)
            _, raw = _read(root, path)
            current = pc.parse_markdown_bytes(raw).frontmatter
            if str(current.get('uid')) != uid:
                raise ValueError('indexed work identity changed; rebuild the composed index')
            derived = segment.derive_segment({**row, **current}, projection._graph.vault_root(uid))
        except Exception as error:
            # Ownership of an unreadable record is unknown: withhold it, name it.
            rows.pop(uid)
            _skipped(diagnostics, uid, 'scope source', error)
            continue
        permitted = projection.visible_segments(viewer)
        if not permitted.ok:
            raise ValueError('current authority unavailable')
        if projection._legacy_segment_aliases.get(derived, derived) not in permitted.value:
            rows.pop(uid)
            continue
        rows[uid] = {**row, **current}
    owned = {uid for uid, row in rows.items()
             if row.get('type') in WORK_TYPES and row.get('owner') in owners and row.get('state', 'active') != 'archived'
             and row.get('status') not in ('done', 'complete', 'completed', 'retired', 'cancelled', 'closed')}
    wanted = owned | (set(include_uids) & set(rows))
    for uid in tuple(wanted):
        # One declared hop from exact source bytes. The canonical normalizer
        # owns scalar/structured aliases, precedence and conflict diagnostics.
        try:
            path = pointers.source_path(uid)
            _, raw = _read(root, path)
            relations = work_graph.markdown_relations(raw, source_locator=str(path))
            if relations.source_uid != uid:
                raise ValueError('work relationship source identity changed')
        except Exception as error:
            # e.g. an unquoted numeric `uid:` the relation normalizer refuses.
            # Whether the record itself is delivered is the capture's decision
            # (it names its own skip); only the dependency hop is unknown here.
            diagnostics.append(f'record {uid} dependencies withheld: {type(error).__name__}: {error}')
            continue
        if relations.diagnostics:
            # The record itself is delivered; its declared dependencies are
            # unknown, so the scope is partial and says which record and why.
            details = ', '.join(f'{d.code} ({d.field})' for d in relations.diagnostics)
            diagnostics.append(f'record {uid} dependencies withheld: source relationships need correction: {details}')
            continue
        wanted.update(edge.target_uid for edge in relations.relations
                      if edge.registered and edge.target_uid in rows)
    return {uid: rows[uid] for uid in sorted(wanted)}, sorted(owned), sorted(diagnostics)


def capture_inventory(root, agent, principal, *, include_uids=(), projection=None):
    # Same lock as native source/index writers, read-only: no transaction repair.
    # A busy writer is a bounded unavailable capture, never a lifecycle gate.
    with index_surfaces.index_write_lock(Path(root), timeout_seconds=3, recover=False):
        return _capture_inventory_locked(root, agent, principal, include_uids=include_uids, projection=projection)


def _capture_inventory_locked(root, agent, principal, *, include_uids=(), projection=None):
    """No bodies retained. Completeness is scoped and requires trusted enumeration."""
    root = Path(root).resolve()
    projection = projection or vp.ViewerProjection.from_repo_root(root)
    viewer = vp.Viewer(principal_uid=principal)
    records, roots, diagnostics = _scope_records(root, agent, principal, projection, viewer, include_uids)
    resolver = projection._resolver
    if resolver is None:
        raise ValueError('current authority unavailable')
    authority = str(resolver.revision)
    permitted = projection.visible_segments(viewer)
    if not permitted.ok:
        raise ValueError('current authority unavailable')
    reader = StudioBodyReader(root, root/'vault/files', records)
    inventory, captures, skipped = {}, {}, set()
    for uid, row in records.items():
        try:
            source = reader.source(uid)
            pointer = reader.source_path(uid)
            pointer_path, pointer_raw = _read(root, pointer)
            current = pc.parse_markdown_bytes(pointer_raw).frontmatter
            for field in _SCOPED_FIELDS:
                if field in current and field in row and _scoped_value(field, current[field]) != _scoped_value(field, row[field]):
                    raise ValueError(f'scoped metadata changed ({field}); rebuild the composed index')
            if str(current.get('uid')) != uid:
                raise ValueError('source identity changed; rebuild the composed index')
            source_root = Path(projection._graph.vault_root(uid)).resolve()
            derived = segment.derive_segment({**row, **current}, source_root)
            audience = projection._legacy_segment_aliases.get(derived, derived)
        except Exception as error:
            skipped.add(uid)
            _skipped(diagnostics, uid, 'inventory source', error)
            continue
        if audience not in permitted.value:
            # Never retain a now-hidden identifier or count as deletion.
            continue
        try:
            namespace, namespace_status = orient_usage.source_namespace(root, projection, uid)
            if namespace_status == 'local-path-only':
                raise ValueError('source namespace unavailable')
        except Exception as error:
            skipped.add(uid)
            _skipped(diagnostics, uid, 'inventory namespace', error)
            continue
        captures[pointer_path] = _hash(pointer_raw)
        captures[Path(source.citation_path)] = source.revision_sha256
        inventory[uid] = dict(uid=uid, namespace=namespace, audience=audience,
            source_kind=source.source_kind, locator=source.citation_path,
            revision_sha256=source.revision_sha256, body_sha256=_hash(source.body),
            metadata_sha256=_hash(_json(current).encode()),
            source_pointer_sha256=_hash(pointer_raw))
    # Verify both source bytes and authority again before certifying the endpoint.
    for path, digest in captures.items():
        if _hash(path.read_bytes()) != digest:
            raise ValueError('source changed during capture')
    refreshed = vp.ViewerProjection.from_repo_root(root)
    if str(refreshed._resolver.revision) != authority:
        raise ValueError('authority changed during capture')
    again, again_roots, _ = _scope_records(root, agent, principal, refreshed, viewer, include_uids)
    if set(again) != set(records) or again_roots != roots:
        raise ValueError('scope changed during capture')
    # Delivered roots are the owned records actually captured; each withheld
    # one is named in diagnostics, so partial is never mistaken for complete.
    return dict(status='partial' if diagnostics else 'complete', scope=SCOPE, work_types=list(WORK_TYPES),
                roots=[uid for uid in roots if uid not in skipped], declared_uids=list(include_uids),
                principal=principal, authority_revision=authority, sources=inventory,
                diagnostics=sorted(diagnostics), captured_at=datetime.now(timezone.utc).isoformat())


def capture_retirement_baseline(root, agent, generation, letter_ref, *, principal=None):
    """Best effort by contract; caller records failures and still closes lifecycle."""
    root = Path(root).resolve()
    try:
        principal = principal or principal_for(root, agent)
        letter, raw = _read(root, letter_ref)
        if not raw.strip():
            raise ValueError('real retirement letter unavailable')
        studio = _module('tropo-mint-id').read_studio_identity(root=root)['studio_id']
        binding = dict(schema=SCHEMA, studio_id=studio, agent=agent, generation=generation,
                       letter=str(letter.relative_to(root)), letter_sha256=_hash(raw))
        path = root/'agents'/agent/'.tropo-capsule/boot-baselines'/(generation + '.json')
        if path.exists():
            old = json.loads(path.read_text())
            if any(old.get(k) != v for k, v in binding.items()) or old.get('inventory', {}).get('status') != 'complete':
                raise ValueError('existing create-only baseline has incompatible binding')
            current = capture_inventory(root, agent, principal)
            comparable = lambda value: {k:value.get(k) for k in ('scope','roots','declared_uids','principal','authority_revision','sources')}
            if comparable(current) != comparable(old['inventory']):
                raise ValueError('orphan baseline is no longer current; preserved as unavailable')
            return dict(status='captured', path=str(path.relative_to(root)), sha256=_hash(path.read_bytes()))
        inventory = capture_inventory(root, agent, principal)
        if inventory['status'] != 'complete':
            # Endpoints compare complete inventories only; name what withheld it.
            raise ValueError('scoped inventory partial; baseline not written: '
                             + '; '.join(inventory.get('diagnostics', [])[:3]))
        if _hash(letter.read_bytes()) != binding['letter_sha256']:
            raise ValueError('letter changed during capture')
        data = _json({**binding, 'inventory': inventory}).encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive create: interruption leaves evidence, never silently replaced.
        with path.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        return dict(status='captured', path=str(path.relative_to(root)), sha256=_hash(data))
    except Exception as error:
        return dict(status='unavailable', reason=str(error))


def compare_endpoints(root, agent, predecessor, letter, current, projection, viewer):
    unavailable = lambda reason: dict(status='unavailable', reason=reason, semantics='source endpoints; not intervening history')
    ref = predecessor.get('boot_baseline') or {}
    if ref.get('status') != 'captured':
        return unavailable('predecessor baseline unavailable')
    try:
        expected_path = root/'agents'/agent/'.tropo-capsule/boot-baselines'/(predecessor['gen']+'.json')
        path, raw = _read(root, ref['path'])
        if path != expected_path.resolve() or _hash(raw) != ref['sha256']:
            raise ValueError('baseline path/digest mismatch')
        baseline = json.loads(raw)
        studio = _module('tropo-mint-id').read_studio_identity(root=root)['studio_id']
        expected = dict(schema=SCHEMA, studio_id=studio, agent=agent, generation=predecessor['gen'],
                        letter=letter['path'], letter_sha256=letter['sha256'])
        if any(baseline.get(k) != v for k, v in expected.items()):
            raise ValueError('baseline binding mismatch')
        old = baseline['inventory']
        if old['status'] != 'complete' or current['status'] != 'complete' or old['scope'] != current['scope'] or old['principal'] != current['principal']:
            raise ValueError('endpoints are not complete/comparable')
        visible = projection.visible_segments(viewer)
        if not visible.ok:
            raise ValueError('current authority unavailable')
        before = {uid: row for uid, row in old['sources'].items() if row['audience'] in visible.value}
        after = {uid: row for uid, row in current['sources'].items() if row['audience'] in visible.value}
        # If the old UID still exists but its current authority hides it, omit
        # both endpoints. Revocation is never a source removal.
        admitted = set(oc._visible(projection, viewer, before))
        removed_unknown = {uid for uid in set(before)-admitted if not projection._graph.has_node(uid)}
        before = {uid: row for uid, row in before.items() if uid in admitted}
        with sqlite3.connect(f"file:{root/'vault/00-index.sqlite'}?mode=ro", uri=True) as connection:
            rows = oc._records(connection, frozenset(before))
        reader = StudioBodyReader(root, root/'vault/files', rows)
        for uid in tuple(before):
            pointer = reader.source_path(uid)
            _, source_raw = _read(root, pointer)
            source_fm = pc.parse_markdown_bytes(source_raw).frontmatter
            if str(source_fm.get('uid')) != uid:
                raise ValueError('prior source identity changed')
            derived = segment.derive_segment({**rows[uid], **source_fm}, projection._graph.vault_root(uid))
            if projection._legacy_segment_aliases.get(derived, derived) not in visible.value:
                before.pop(uid)
                after.pop(uid, None)
        if removed_unknown:
            return unavailable('prior source authority or existence is no longer resolvable')
        return dict(status='complete', semantics='source endpoints; entering scope is not creation',
                    entered_scope=sorted(set(after)-set(before)), left_scope=sorted(set(before)-set(after)),
                    changed=sorted(uid for uid in set(before)&set(after) if any(before[uid].get(k)!=after[uid].get(k)
                        for k in ('namespace','revision_sha256','metadata_sha256','locator'))))
    except Exception as error:
        return unavailable(str(error))


def _letter_candidates(agent, predecessor_gen, predecessor):
    """Where the letter may be, in order: the lineage field, then the transfers file."""
    candidates = []
    if predecessor and predecessor.get('letter'):
        candidates.append(('lineage-letter-field', str(predecessor['letter'])))
    fallback = (Path('agents') / agent / 'transfers' / (str(predecessor_gen) + '.md')).as_posix()
    if all(Path(ref) != Path(fallback) for _, ref in candidates):
        candidates.append(('transfers-file', fallback))
    return candidates


def predecessor_letter(root, agent, predecessor_gen, predecessor):
    """The predecessor's actual letter: the lineage `letter` field, else its transfers file.

    A retirement may author `agents/<slug>/transfers/<GEN>.md` in place and
    close without `--letter` (Metis's contract), which leaves no lineage field.
    The file is still the letter; reading only the field reports it missing.
    """
    root = Path(root).resolve()
    if not predecessor_gen:
        return {'status': 'no-predecessor'}
    attempts = []
    if not (predecessor and predecessor.get('letter')):
        attempts.append('lineage-letter-field: predecessor retirement row carries no letter'
                        if predecessor else 'lineage-letter-field: predecessor has no retirement row')
    for basis, ref in _letter_candidates(agent, predecessor_gen, predecessor):
        try:
            path, raw = _read(root, ref)
            if not raw.strip():
                raise ValueError('letter is empty')
            text = raw.decode()
        except (OSError, ValueError, UnicodeError) as error:
            reason = f'{ref} does not exist' if isinstance(error, FileNotFoundError) else str(error)
            attempts.append(f'{basis}: {reason}')
            continue
        return dict(status='available', basis=basis, path=str(path.relative_to(root)), sha256=_hash(raw), text=text)
    return dict(status='unavailable', reason='; '.join(attempts))


def orient_current_boot(root, *, agent, generation=None, principal=None, k=8, body_budget=400000,
                        projection=None, ranking_time=None):
    root = Path(root).resolve()
    identity = lifecycle_target.resolve(root, agent, generation, use_binding=not bool(generation))
    actual_principal = principal_for(root, agent)
    if principal and principal != actual_principal:
        raise ValueError('boot viewer conflicts with actual agent identity')
    principal = actual_principal
    projection = projection or vp.ViewerProjection.from_repo_root(root)
    viewer = vp.Viewer(principal_uid=principal)
    births = [r for r in lifecycle_target.rows(root/'agents'/agent/'lineage.jsonl') if r.get('t')=='born']
    position = next(i for i, row in enumerate(births) if row.get('gen') == identity['gen'])
    predecessor_gen = births[position-1]['gen'] if position else None
    predecessor = next((r for r in lifecycle_target.rows(root/'agents'/agent/'lineage.jsonl')
                        if r.get('t')=='retired' and r.get('gen')==predecessor_gen), None)
    letter = predecessor_letter(root, agent, predecessor_gen, predecessor)
    try:
        current = capture_inventory(root, agent, principal, projection=projection)
    except Exception as error:
        current = dict(status='unavailable', reason=str(error), roots=[], diagnostics=[str(error)])
    packet = oc.assemble_packet(root, question='current open work for ' + agent, principal=principal,
        include_uids=current.get('roots', []), k=k, body_budget=body_budget, projection=projection, viewer=viewer,
        ranking_time=ranking_time)
    if current['status'] in ('complete', 'partial'):
        rechecked = capture_inventory(root, agent, principal)
        stable_fields = ('scope','roots','declared_uids','principal','authority_revision','sources')
        if any(current.get(key) != rechecked.get(key) for key in stable_fields):
            raise ValueError('current boot source/authority changed before delivery; retry orient')
    # The endpoint is the source-level delta between the predecessor's
    # retirement baseline and this boot's inventory. Name the missing side.
    if not predecessor_gen:
        comparison = dict(status='no-predecessor', reason='first generation; no fictional comparison')
    elif letter['status'] != 'available':
        comparison = dict(status='unavailable', reason='predecessor letter unavailable; the baseline is bound to it',
                          semantics='source endpoints; not intervening history')
    elif current['status'] != 'complete':
        comparison = dict(status='unavailable', reason=f"current inventory {current['status']}; endpoints compare complete inventories only",
                          semantics='source endpoints; not intervening history')
    else:
        comparison = compare_endpoints(root, agent, predecessor or {}, letter, current, projection, viewer)
    evidence = packet.evidence
    evidence['current_boot'] = dict(agent=agent, generation=identity['gen'], identity_basis=identity['identity_basis'],
        open_work=[{**row, 'source':current.get('sources',{}).get(row['uid'])} for row in evidence['inventory'] if row['uid'] in current.get('roots',[])],
        predecessor_generation=predecessor_gen, letter=letter, soul=boot_identity.resolve_soul(root, agent).to_dict(),
        memory=dict(agent=str(memory_surfaces.agent_index(root, agent)), studio=str(memory_surfaces.studio_index(root))),
        endpoint=comparison, current_inventory_status=current['status'],
        inventory_identity=_hash(_json({k:current.get(k) for k in ('scope','roots','declared_uids','principal','authority_revision','sources')}).encode()),
        diagnostics=list(current.get('diagnostics') or ([] if current['status'] == 'complete' else [current.get('reason')])))
    encoded = _json(evidence)
    return oc.ContextPacket(encoded, packet.observations_json, orient_usage._issue_snapshot(root, encoded))


BOUNDED_VIEW = 'orient-boot-bounded/1'
_OPEN_REQUEST_STATES = ('unanswered', 'progress')


def _instant(value):
    """An ISO time or bare date as an aware UTC instant; None when unreadable."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace('Z', '+00:00')
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _addressed_uids(root, agent, principal):
    """The identities a message to this agent is addressed to: principal and agent root.

    Returns (addressed, unreadable): an agent record that cannot be read is
    named, never silently dropped from the addressing it might have widened.
    """
    addressed, unreadable = {principal}, []
    for path in sorted((root/'vault/agents').glob('*.md')):
        try:
            record = boot_identity.parse_frontmatter(path.read_text())
        except (OSError, UnicodeError, ValueError) as error:
            unreadable.append(f'{path.relative_to(root).as_posix()}: {error}')
            continue
        if record.get('party_uid') == principal or record.get('agent') == agent:
            addressed.update(str(record[key]) for key in ('party_uid', 'agent_root_uid') if record.get(key))
    return addressed, unreadable


def _window_start(root, agent, generation, predecessor_gen):
    """The predecessor's birth, else this generation's: where 'recent' begins."""
    births = {row.get('gen'): row.get('at') for row in lifecycle_target.rows(root/'agents'/agent/'lineage.jsonl')
              if row.get('t') == 'born'}
    for gen in (predecessor_gen, generation):
        if gen and _instant(births.get(gen)) is not None:
            return gen, births[gen], _instant(births[gen])
    return None, None, None


def _compact_event(event, text_chars, ref_cap):
    row = dict(event)
    content, truncated = {}, {}
    for key, value in (event.get('content') or {}).items():
        if isinstance(value, str) and len(value) > text_chars:
            content[key] = value[:text_chars]
            truncated[key] = len(value)
        else:
            content[key] = value
    row['content'] = content
    if truncated:
        row['content_truncated_from_chars'] = truncated
    refs = list(event.get('record_refs') or ())
    if len(refs) > ref_cap:
        row['record_refs'] = refs[:ref_cap]
        row['record_refs_total'] = len(refs)
    return row


OPEN_WORK_FIELDS = ('uid', 'title', 'type', 'status', 'rank', 'relation', 'locator', 'source_home_status')
OPEN_WORK_SOURCE_FIELDS = ('namespace', 'audience', 'source_kind', 'revision_sha256')


def _lean_work(row):
    """One open-work row as the boot step reads it; ranking evidence stays in the full packet."""
    lean = {field: row[field] for field in OPEN_WORK_FIELDS if field in row}
    source = row.get('source')
    lean['source'] = ({field: source.get(field) for field in OPEN_WORK_SOURCE_FIELDS}
                      if isinstance(source, dict) else source)
    return lean


def bounded_boot_view(root, packet, *, open_work_cap=120, diagnostic_cap=50, pending_cap=20, recent_cap=30,
                      text_chars=500, ref_cap=12):
    """The boot step's readable view of one delivered boot packet.

    A projection of the packet already delivered and recorded, never a second
    capture. `current_boot` keeps every field; its open-work rows carry their
    identity, state and source revision (ranking evidence stays in the full
    packet). Activity is a capped window addressed to this agent or about its
    open work: unanswered requests first at any age (answered-state, not
    watermark), then newest first since the predecessor's birth. Every cap and
    projection reports what it withheld; nothing is dropped silently. The full
    packet stays the default output for its readers.
    """
    root = Path(root).resolve()
    evidence = packet['evidence']
    full_boot = evidence['current_boot']
    work_rows = full_boot.get('open_work') or []
    diagnostics = full_boot.get('diagnostics') or []
    boot = {**full_boot, 'open_work': [_lean_work(row) for row in work_rows[:open_work_cap]],
            'diagnostics': diagnostics[:diagnostic_cap]}
    activity = evidence.get('activity') or {}
    principal = evidence['viewer']['principal_uid']
    addressed, unreadable = _addressed_uids(root, full_boot['agent'], principal)
    work = {row['uid'] for row in work_rows}
    since_gen, since_at, since = _window_start(root, full_boot['agent'], full_boot['generation'],
                                               full_boot.get('predecessor_generation'))
    events = activity.get('events') or []
    relevant = [event for event in events
                if event.get('subject') in addressed or work.intersection(event.get('record_refs') or ())]
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    newest_first = lambda rows: sorted(rows, key=lambda event: _instant(event.get('time')) or oldest, reverse=True)
    pending = newest_first(event for event in relevant if event.get('request_state') in _OPEN_REQUEST_STATES)
    recent = newest_first(event for event in relevant if event.get('request_state') not in _OPEN_REQUEST_STATES
                          and (since is None or (_instant(event.get('time')) or oldest) >= since))
    inventory = evidence.get('inventory') or []
    return {
        'packet_version': packet.get('packet_version'),
        'view': dict(kind=BOUNDED_VIEW,
            full_packet='run the same command without --bounded for the full packet; this view omits inventory, '
                        'blocks, open-work ranking evidence and activity outside the window',
            current_boot=dict(open_work_total=len(work_rows), open_work_returned=len(boot['open_work']),
                              open_work_fields=list(OPEN_WORK_FIELDS), open_work_source_fields=list(OPEN_WORK_SOURCE_FIELDS),
                              diagnostics_total=len(diagnostics), diagnostics_returned=len(boot['diagnostics'])),
            omitted=dict(inventory_rows=len(inventory), blocks=len(evidence.get('blocks') or []),
                         open_work_rows=len(work_rows) - len(boot['open_work']),
                         diagnostics=len(diagnostics) - len(boot['diagnostics']),
                         activity_events=len(events) - min(len(pending), pending_cap) - min(len(recent), recent_cap))),
        'evidence': {
            'schema_version': evidence.get('schema_version'),
            'current_boot': boot,
            'activity': dict(status=activity.get('status'), reason=activity.get('reason'), total_count=activity.get('count'),
                window=dict(addressed_uids=sorted(addressed), since_generation=since_gen, since=since_at,
                    basis='events addressed to the principal or agent root, or referencing open work; '
                          'unanswered requests at any age, then events since the predecessor birth, newest first',
                    relevant_count=len(relevant), pending_count=len(pending), recent_count=len(recent),
                    pending_cap=pending_cap, recent_cap=recent_cap, text_chars=text_chars,
                    unreadable_agent_records=unreadable),
                pending=[_compact_event(event, text_chars, ref_cap) for event in pending[:pending_cap]],
                recent=[_compact_event(event, text_chars, ref_cap) for event in recent[:recent_cap]]),
            'viewer': evidence.get('viewer'),
            'snapshot': {'identity': (evidence.get('snapshot') or {}).get('identity')},
            'diagnostics': evidence.get('diagnostics'),
        },
        'observations': packet.get('observations'),
    }


def _delivery_path(root, agent, generation):
    return root/'agents'/agent/'.tropo-capsule/boot-delivery'/(generation+'.json')


def record_boot_delivery(root, packet):
    """Delivery is an operational observation, never a read/use attestation."""
    root = Path(root).resolve()
    ev, obs = packet.evidence, json.loads(packet.observations_json)
    boot = ev['current_boot']
    record = dict(schema='orient-boot-delivery/1', root=str(root), agent=boot['agent'],
        generation=boot['generation'], request_id=obs['request_id'], snapshot=ev['snapshot']['identity'],
        source_revisions={row['locator']: row['revision_sha256'] for row in ev['blocks']},
        authority_revision=(ev.get('chunk_mapping') or {}).get('authority_revision'),
        inventory_identity=boot['inventory_identity'],
        delivered_at=datetime.now(timezone.utc).isoformat(), observed_reads=False, use=None)
    letter = boot['letter']
    if letter.get('status') == 'available':
        record['source_revisions'][str(root/letter['path'])] = letter['sha256']
    path = _delivery_path(root, boot['agent'], boot['generation'])
    lifecycle_target.atomic_write(path, _json(record))
    return record


def ensure_boot_delivery(root, agent, generation=None, completed=True):
    """Check exact target, then one bounded recovery; always a diagnostic result.

    `completed` is passed through to lifecycle_target.resolve unchanged. The
    default keeps its meaning of a complete boot; only a caller that runs inside
    the boot it reports on (the closing boot-read report, before Agent Active is
    written) passes False (task f015f15fbdd4).
    """
    import subprocess
    root = Path(root).resolve()
    attempted = False
    try:
        identity = lifecycle_target.resolve(root, agent, generation, completed=completed,
                                            use_binding=not bool(generation))
        generation = identity['gen']
        path = _delivery_path(root, agent, generation)
        try:
            if path.is_file():
                record = json.loads(path.read_text())
                if record.get('root') == str(root) and record.get('agent') == agent and record.get('generation') == generation:
                    revisions = record.get('source_revisions')
                    projection = vp.ViewerProjection.from_repo_root(root)
                    authority = str(projection._resolver.revision) if projection._resolver else None
                    inventory = capture_inventory(root, agent, principal_for(root, agent), projection=projection)
                    inventory_identity = _hash(_json({k:inventory.get(k) for k in ('scope','roots','declared_uids','principal','authority_revision','sources')}).encode())
                    if revisions and inventory_identity == record.get('inventory_identity') and authority == record.get('authority_revision') and all(
                            _hash(Path(p).read_bytes()) == digest for p, digest in revisions.items()):
                        return dict(status='delivered', request_id=record['request_id'], recovery_attempted=False,
                                    observed_reads=False, use=None)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Unverifiable receipt: take the same bounded recovery door.
        command = [sys.executable, '-B', str(Path(__file__).resolve().parents[1]/'tropo-orient.py'),
                   '--root', str(root), '--boot', '--as', agent, '--generation', generation, '--packet']
        attempted = True
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise ValueError('bounded orient recovery failed: ' + (result.stderr or result.stdout)[-1200:])
        payload = json.loads(result.stdout)
        return dict(status='recovered', recovery_attempted=True, observed_reads=False, use=None,
                    packet=payload, request_id=payload['observations']['request_id'])
    except Exception as error:
        return dict(status='unavailable', reason=str(error), recovery_attempted=attempted, observed_reads=False, use=None)
