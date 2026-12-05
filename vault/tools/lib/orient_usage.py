"""Current-authority chunk lookup, scoped observations and explicit usage feedback.

An in-process snapshot handle binds packet bytes to issued chunks. Serialized
segment claims never attest authority. Feedback resolves an observed local
ranked-set binding, revalidates source/visibility, and uses the existing strict
capture boundary. Invocation, delivery and partial feedback never imply use.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

from lib import audience_gate, capture_segment, pruning_contract as pc, segment
from lib import viewer_projection as vp
from lib.distiller_edge import source_bound_chunks
from lib.orient_stage_c import StudioBodyReader
from lib.original_access import for_viewer

_ISSUER = object()
_IDENTITY_READER = None


class ChunkMappingError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, init=False)
class ChunkSnapshot:
    evidence_sha256: str
    studio_root: str
    snapshot_id: str
    viewer_json: str
    chunks_json: str
    _issuer: object = field(repr=False, compare=False)

    def __new__(cls, *args, **kwargs):
        raise TypeError("chunk snapshots are issued by packet assembly")


def _issue_snapshot(studio_root, evidence_json):
    evidence = json.loads(evidence_json)
    value = object.__new__(ChunkSnapshot)
    for name, item in {
        'evidence_sha256': hashlib.sha256(evidence_json.encode()).hexdigest(),
        'studio_root': str(Path(studio_root).resolve()),
        'snapshot_id': evidence['snapshot']['identity'],
        'viewer_json': json.dumps(evidence['viewer'], sort_keys=True),
        'chunks_json': json.dumps(evidence['blocks'], sort_keys=True),
        '_issuer': _ISSUER,
    }.items():
        object.__setattr__(value, name, item)
    return value


def source_namespace(studio_root, projection, uid):
    """Use the existing vault/Studio identity; mark path-bound fallback explicitly."""
    global _IDENTITY_READER
    source_root = Path(projection._graph.vault_root(uid)).resolve()
    vault_uid = segment.read_vault_manifest_uid(source_root)
    if vault_uid:
        return 'vault:' + vault_uid, 'vault-identity'
    if _IDENTITY_READER is None:
        spec = importlib.util.spec_from_file_location('_orient_namespace_identity',
            Path(__file__).resolve().parents[1] / 'tropo-mint-id.py')
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _IDENTITY_READER = module.read_studio_identity
    try:
        identity = _IDENTITY_READER(root=source_root)
        return 'studio:' + identity['studio_id'], 'studio-identity'
    except (OSError, ValueError, RuntimeError):
        # A plain/uninitialized fixture still has a real local namespace. Do not
        # claim global portability or a fabricated Studio identity for it.
        return source_root.as_uri(), 'local-path-only'


def _fresh_projection(projection):
    """Reuse authority/graph handles, but never their old visibility memo."""
    if not isinstance(projection, vp.ViewerProjection):
        raise ChunkMappingError('AUTHORITY_UNAVAILABLE', 'a current ViewerProjection is required')
    return vp.ViewerProjection(projection._graph, resolver=projection._resolver,
        lattice=projection._lattice, resolver_error=projection._resolver_error,
        os_segment=projection._os_segment, legacy_segment_aliases=projection._legacy_segment_aliases,
        audience_context=projection._audience_context)


class _CaptureOrder:
    """Only an interface adapter: the existing audience policy decides order."""
    def __init__(self, policy, segment_audiences=None):
        self.policy = policy
        self.segment_audiences = segment_audiences or {}

    def is_equal_or_wider(self, wider, narrower):
        return self.policy.can_reference(self.segment_audiences.get(narrower, narrower),
                                         self.segment_audiences.get(wider, wider))


def _audience(policy, derived):
    resolved = policy.resolve_audience(derived)
    if not resolved.ok:
        resolved = policy.resolve_vault_audience(derived)
    if not resolved.ok:
        raise ChunkMappingError('SEGMENT_UNRESOLVED', 'derived segment has no current audience binding')
    return 'os' if resolved.value.kind == 'os' else resolved.value.group_uid


def resolve_chunk_mapping(packet, chunk_ids=None, *, viewer, projection=None,
                          _screen_current=False, _history=False, _required_uids=(), _history_uids=(), _metadata_only=False):
    """Actual mapping consumer: current visibility, source revision and comparability.

    Returns no trusted rows on any refusal. The result is a presentation of a
    checked mapping, not a user-supplied event attestation; feedback must call
    this consumer again. This lookup emits no used/unused or usage event.
    """
    try:
        token = getattr(packet, '_chunk_snapshot', None)
        if type(token) is not ChunkSnapshot or token._issuer is not _ISSUER:
            raise ChunkMappingError('SNAPSHOT_UNTRUSTED', 'reassemble the packet from current sources')
        if hashlib.sha256(packet.evidence_json.encode()).hexdigest() != token.evidence_sha256:
            raise ChunkMappingError('SNAPSHOT_MISMATCH', 'packet bytes differ from the issued snapshot')
        if json.dumps(vars(viewer), sort_keys=True) != token.viewer_json:
            raise ChunkMappingError('VIEWER_MISMATCH', 'chunk snapshot belongs to another viewer')
        blocks = json.loads(token.chunks_json)
        known = {block['chunk_id']: block for block in blocks}
        if len(known) != len(blocks):
            raise ChunkMappingError('CHUNK_UNKNOWN', 'issued chunk IDs are not unique')
        wanted = tuple(known) if chunk_ids is None else tuple(chunk_ids)
        if not wanted:
            raise ChunkMappingError('EMPTY_CHUNKS', 'no source chunks are available')
        if len(set(wanted)) != len(wanted) or any(uid not in known for uid in wanted):
            raise ChunkMappingError('CHUNK_UNKNOWN', 'requested chunks are not the issued ordered set')
        root = Path(token.studio_root)
        projection = _fresh_projection(projection or vp.ViewerProjection.from_repo_root(root))
        source_uids = tuple(dict.fromkeys(known[uid]['uid'] for uid in wanted))
        visible = projection.filter_visible_uids(source_uids, viewer)
        if not visible.ok:
            raise ChunkMappingError('AUTHORITY_UNAVAILABLE', 'current viewer authority cannot be resolved')
        if set(visible.value) != set(source_uids):
            raise ChunkMappingError('ACCESS_DENIED', 'source visibility is no longer available to this viewer')
        mounts = getattr(projection._audience_context, 'mounts', ())
        try:
            policy = audience_gate.load_policy(root, mount_bindings=mounts)
        except Exception as error:
            raise ChunkMappingError('AUTHORITY_UNAVAILABLE', 'current audience policy cannot be verified') from error
        if projection._resolver is None or projection._resolver.revision != policy.resolver.revision:
            raise ChunkMappingError('AUTHORITY_MISMATCH', 'projection and policy name different authority revisions')
        authority_view = vp.ViewerProjection.from_resolver(projection._graph, policy.resolver,
                                                           audience_context=policy.context)
        try:
            home_groups = authority_view._home_segments(viewer.principal_uid)
        except Exception as error:
            raise ChunkMappingError('AUTHORITY_UNAVAILABLE', 'current group directory cannot be resolved') from error
        # Reuse the packet's existing metadata decoder after visibility. A fresh
        # reader then verifies the exact original source and extraction cache.
        from lib.orient_context import _records, _source_pruning
        from lib import index_surfaces
        with sqlite3.connect(f"file:{root / 'vault/00-index.sqlite'}?mode=ro", uri=True) as conn:
            if _screen_current:
                candidates = tuple(row[0] for row in conn.execute("SELECT uid FROM entries"))
                admitted = projection.filter_visible_uids(candidates, viewer)
                if not admitted.ok:
                    raise ChunkMappingError('AUTHORITY_UNAVAILABLE', 'current pruning authority unavailable')
                records = _records(conn, frozenset(admitted.value))
            else:
                records = _records(conn, frozenset(source_uids))
        current_records = [r for r in records.values() if not index_surfaces.is_archive_record(r)]
        try:
            origin_studio = pc.resolve_origin_studio(root)
        except pc.PruningContractError:
            origin_studio = None
        current_blocks = []
        reader = StudioBodyReader(root, root/'vault/files', records,
                                 original_access=for_viewer(root, projection, viewer))
        source_chunks, audiences, raw_segments, revalidate = {}, {}, {}, {}
        for uid in source_uids:
            pointer = reader.source_path(uid)
            pointer_snapshot = pc.read_markdown_snapshot(pointer)
            if pc.source_scalar(pointer_snapshot.frontmatter_text, 'uid') != uid:
                raise ChunkMappingError('SOURCE_STALE', 'source identity changed')
            # Source truth wins over stale index metadata for source-path and
            # visibility classification; no per-record segment claim is read.
            records[uid] = {**records[uid], **pointer_snapshot.frontmatter, 'path': str(pointer.relative_to(root))}
            source = reader.source(uid)
            if source.source_kind == 'governed-body':
                # Classification and text must describe the SAME capture, not
                # metadata read before a racing source-body revision.
                source_fm = pc.parse_markdown_bytes(source.source_bytes).frontmatter
                records[uid] = {**records[uid], **source_fm}
            else:
                revalidate[pointer] = hashlib.sha256(pointer_snapshot.raw).hexdigest()
            revalidate[Path(source.citation_path)] = source.revision_sha256
            derived = segment.derive_segment(records[uid], projection._graph.vault_root(uid))
            visible_segments = projection.visible_segments(viewer)
            compared = projection._legacy_segment_aliases.get(derived, derived)
            if not visible_segments.ok or compared not in visible_segments.value:
                raise ChunkMappingError('ACCESS_DENIED', 'current source visibility no longer permits this viewer')
            source_root = Path(projection._graph.vault_root(uid))
            vault_uid = segment.read_vault_manifest_uid(source_root)
            if vault_uid:
                binding = policy.context.mount_for_vault(vault_uid)
                if binding is None:
                    raise ChunkMappingError('MOUNT_UNVERIFIED', 'source vault has no pinned audience binding')
                manifest_raw = (source_root/'.tropo/vault-manifest.md').read_bytes()
                manifest = pc.parse_markdown_bytes(manifest_raw).frontmatter
                bound = policy.resolve_manifest_audience(binding.manifest_path,
                    manifest.get('audience'), manifest_bytes=manifest_raw)
                if not bound.ok:
                    raise ChunkMappingError('MOUNT_STALE', 'source vault manifest no longer matches its audience pin')
                revalidate[source_root/'.tropo/vault-manifest.md'] = hashlib.sha256(manifest_raw).hexdigest()
            audiences[uid] = _audience(policy, derived)
            if audiences[uid] != 'os':
                # Viewer.private_segment_uid is a read-context hint, not proof
                # that this principal owns a private leaf. Resolve actual access
                # through the freshly verified policy's own group directory.
                permitted = [policy.can_reference(home, audiences[uid]) for home in home_groups]
                if not any(answer.ok and answer.value for answer in permitted):
                    raise ChunkMappingError('ACCESS_DENIED', 'current authority does not grant this principal the source audience')
            raw_segments[uid] = derived
            namespace, namespace_status = source_namespace(root, projection, uid)
            if namespace_status == 'local-path-only':
                raise ChunkMappingError('NAMESPACE_UNVERIFIED', 'only a local path namespace is available; no portable source identity')
            domain = 'raw-post-frontmatter' if source.source_kind == 'governed-body' else 'extracted-text'
            recomputed, _ = source_bound_chunks(source_uid=uid, source_namespace=namespace,
                revision_sha256=source.revision_sha256, domain=domain, body_bytes=source.body)
            decision = None
            if _screen_current:
                exception = 'explicit-history' if _history or uid in _history_uids else 'task-context' if uid in _required_uids else None
                decision = _source_pruning(uid, source, current_records, origin_studio, exception=exception)
                if not decision['eligible']:
                    raise ChunkMappingError('SOURCE_PRUNED', 'current pruning excludes the cached source')
            source_chunks[uid] = (source, {chunk.chunk_id: chunk.as_dict() for chunk in recomputed}, decision)
        mapping = []
        for chunk_id in wanted:
            block = known[chunk_id]
            uid = block['uid']
            source, current, decision = source_chunks[uid]
            found = current.get(chunk_id)
            if found is None or source.citation_path != block['locator']:
                raise ChunkMappingError('SOURCE_STALE', 'chunk source/domain/revision or locator changed')
            expected_fields = _chunk_metadata(found) if _metadata_only else found
            if any(block.get(key) != value for key, value in expected_fields.items()):
                raise ChunkMappingError('CHUNK_MISMATCH', 'chunk evidence differs from exact current source')
            if _screen_current:
                current_blocks.append({**found, 'uid': uid, 'locator': source.citation_path,
                    'delivery_tier': 'governed', 'source_kind': source.source_kind,
                    'imported_origin': source.source_kind != 'governed-body', 'pruning': decision})
            mapping.append({'chunk_id': chunk_id, 'source_uid': uid,
                'source_namespace': found['source_namespace'], 'derived_segment': raw_segments[uid],
                'segment': audiences[uid], 'snapshot_id': token.snapshot_id,
                'revision_sha256': source.revision_sha256, 'domain_sha256': found['domain_sha256']})
        # One verification read per source/pointer/manifest, not per chunk.
        for path, expected in revalidate.items():
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ChunkMappingError('SOURCE_STALE', 'source context changed while resolving chunk mapping')
        try:
            attestation = capture_segment.derive_capture_segment(wanted,
                {row['chunk_id']: row['segment'] for row in mapping}, _CaptureOrder(policy))
        except capture_segment.CaptureSegmentError as error:
            raise ChunkMappingError('SEGMENTS_INCOMPARABLE', 'no verified common capture segment') from error
        return {'status': 'trusted', 'snapshot_id': token.snapshot_id,
                'authority_revision': policy.resolver.revision, 'mapping': mapping,
                'capture_segment': attestation.segment, 'diagnostic': None,
                **({'blocks': current_blocks} if _screen_current else {})}
    except ChunkMappingError as error:
        return {'status': 'unavailable', 'mapping': [],
                'diagnostic': {'code': error.code, 'message': str(error)}}
    except Exception as error:
        return {'status': 'unavailable', 'mapping': [],
                'diagnostic': {'code': 'SOURCE_UNAVAILABLE', 'message': type(error).__name__}}


def revalidate_chunk_manifest(studio_root, manifest, *, viewer, projection=None,
                              history=False, required_uids=(), history_uids=(), _metadata_only=False):
    """Rebuild cached extracts from current sources, never cached attestation claims.

    The temporary envelope only routes through the shared exact-source verifier.
    Every chunk field is compared with a newly parsed source, and returned blocks
    are freshly reconstructed. Cached ranks, segments, pruning and mapping rows
    are neither trusted nor returned. No usage event is emitted.
    """
    try:
        if manifest.get('viewer') != vars(viewer):
            raise ChunkMappingError('VIEWER_MISMATCH', 'cache belongs to another viewer')
        blocks = manifest['blocks']
        if any(b.get('delivery_tier') != 'governed' for b in blocks):
            raise ChunkMappingError('EXTERNAL_REVALIDATION_UNAVAILABLE',
                'external sources require a configured permission-aware adapter')
        if not blocks:
            return {'schema_version': 1, 'status': 'empty', 'blocks': [], 'mapping': [], 'diagnostic': None}
        from lib.orient_context import ContextPacket, _canonical
        evidence_json = _canonical({'viewer': vars(viewer), 'blocks': blocks,
            'snapshot': {'identity': hashlib.sha256(_canonical(blocks).encode()).hexdigest()}})
        packet = ContextPacket(evidence_json, '{}', _issue_snapshot(studio_root, evidence_json))
        result = resolve_chunk_mapping(packet, viewer=viewer, projection=projection,
            _screen_current=True, _history=history, _required_uids=required_uids, _history_uids=history_uids, _metadata_only=_metadata_only)
        return {'schema_version': 1, 'blocks': [], **result}
    except (KeyError, TypeError, ValueError) as error:
        return {'schema_version': 1, 'status': 'unavailable', 'blocks': [], 'mapping': [],
            'diagnostic': {'code': getattr(error, 'code', 'MANIFEST_INVALID'), 'message': str(error)}}


# A1 observations extend the existing scoped librarian-log.jsonl exchange rows.
# They are local operational evidence, never canonical memory or use events.
def _log_path(root, principal, projection=None):
    from lib.governed_path import is_governed_uid_shape
    from lib.orient_boot_current import principal_for
    from lib.distiller_model_policy import _path_has_symlink
    root = Path(root).resolve()
    if not is_governed_uid_shape(principal):
        raise ValueError('observation principal must be a resolved governed UID')
    current = _fresh_projection(projection or vp.ViewerProjection.from_repo_root(root))
    allowed = current.visible_segments(vp.Viewer(principal_uid=principal))
    if not allowed.ok or not current._home_segments(principal):
        raise ValueError('observation principal authority unavailable')
    matches = []
    for home in (root/'agents').iterdir() if (root/'agents').is_dir() else ():
        if not home.is_dir() or home.is_symlink():
            continue
        try:
            if principal_for(root, home.name) == principal:
                matches.append(home)
        except (ValueError, OSError):
            continue
    if len(matches) > 1:
        raise ValueError('observation principal has ambiguous agent homes')
    path = ((matches[0]/'.tropo-capsule') if matches else
            root/'.tropo-studio/cache/orient'/principal) / 'librarian-log.jsonl'
    if _path_has_symlink(path, from_root=root):
        raise ValueError('observation log must not traverse a symlink')
    return path


def _log_row(principal, caller, event, request_id, *, task_uid=None, **values):
    import datetime
    return dict(ts=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        task_uid=task_uid, question=None, cited_uids=[], useful=None,
        est_tokens_saved=None, note=None, observation_version='orient-observation/1',
        principal=principal, caller=caller, event=event, request_id=request_id,
        observed_reads=False, use=None, host_usage=(values.get('details') or {}).get('host_usage'),
        cost=(values.get('details') or {}).get('cost'),
        saved_token_estimate=None, **values)


def _append_row(handle, row):
    import os
    handle.seek(0, 2)
    handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False, allow_nan=False)+'\n')
    handle.flush()
    os.fsync(handle.fileno())


def _open_log(path):
    import contextlib, fcntl, os
    @contextlib.contextmanager
    def locked():
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'a+', encoding='utf-8') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield handle
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return locked()


def record_observation(root, *, principal, caller, event, request_id=None, task_uid=None,
                       projection=None, details=None):
    """Best-effort scoped observation. Failure never becomes a new retrieval gate."""
    import uuid
    request_id = request_id or str(uuid.uuid4())
    try:
        path = _log_path(root, principal, projection)
        row = _log_row(principal, caller, event, request_id, task_uid=task_uid,
                       details=details or {})
        with _open_log(path) as handle:
            _append_row(handle, row)
        return {'status':'recorded', 'request_id':request_id}
    except Exception as error:
        return {'status':'unavailable', 'request_id':request_id,
                'diagnostic':{'code':'OBSERVATION_UNAVAILABLE', 'message':str(error)}}


def _chunk_metadata(block):
    """Closed body-free representation; hashes/coordinates reconstruct every quote."""
    keys = ('chunk_id','source_uid','source_namespace','revision_sha256','domain',
            'domain_sha256','char_start','char_end','anchor_version','uid','locator',
            'delivery_tier','source_kind')
    result = {key:block[key] for key in keys if key in block}
    result['span_anchor_sha256'] = hashlib.sha256(block['span_anchor'].encode()).hexdigest()
    result['verified_span'] = {key:block['verified_span'].get(key) for key in ('char_start','char_end')}
    result['context_window'] = {key:block['context_window'].get(key) for key in ('preceding_span','following_span')}
    return result


def record_packet_delivery(root, packet, *, caller, projection=None, prepared=False):
    """Bind the actually delivered ranked set in its principal's exchange log.

    No body text/question is logged; source-bound hashes and span metadata can
    reconstruct the context. Serialized incoming packets cannot create bindings.
    """
    from lib.orient_context import ContextPacket, _canonical
    ev, obs = packet.evidence, json.loads(packet.observations_json)
    principal = ev['viewer']['principal_uid']
    governed = [b for b in ev['blocks'] if b.get('delivery_tier') == 'governed']
    external = list(dict.fromkeys([b['chunk_id'] for b in ev['blocks'] if b.get('delivery_tier') != 'governed']
                    + [b['chunk_id'] for b in ev.get('external_blocks', [])]))
    feedback = {'request_id':obs['request_id'], 'status':'pending',
                'governed_chunk_uids':[b['chunk_id'] for b in governed], 'external_chunk_uids':external}
    try:
        token = getattr(packet, '_chunk_snapshot', None)
        if type(token) is not ChunkSnapshot or token._issuer is not _ISSUER or (
                hashlib.sha256(packet.evidence_json.encode()).hexdigest() != token.evidence_sha256
                or token.studio_root != str(Path(root).resolve())):
            raise ValueError('delivery requires the issued packet, not serialized claims')
        from lib.governed_path import is_governed_uid_shape
        if ev['anchor'].get('status') != 'resolved' or not is_governed_uid_shape(ev['anchor'].get('uid')):
            feedback.update(status='unavailable', diagnostic={'code':'FEEDBACK_ANCHOR_UNAVAILABLE',
                'message':'No visible governed anchor resolved; choose current work before recording use.'})
            obs.update(delivery='prepared' if prepared else 'observed', usage_feedback=feedback)
            record_observation(root, principal=principal, caller=caller, event='feedback-unavailable',
                request_id=obs['request_id'], projection=projection, details={'diagnostic':feedback['diagnostic']})
            return ContextPacket(packet.evidence_json, _canonical(obs), packet._chunk_snapshot)
        path = _log_path(root, principal, projection)
        context = {'viewer':ev['viewer'], 'task_uid':ev['anchor'].get('uid'),
            'snapshot_id':ev['snapshot']['identity'], 'history':ev['scope']['history'],
            'history_uids':ev['scope'].get('include_uids', []),
            'blocks':[_chunk_metadata(b) for b in governed],
            'external_chunk_uids':external}
        row = _log_row(principal, caller, 'packet-prepared' if prepared else 'packet-delivered', obs['request_id'],
            task_uid=context['task_uid'], feedback_context=context,
            details={'model_calls':obs.get('model_calls'), 'duration_seconds':obs.get('duration_seconds'),
                     'tier_execution':{'governed':len(governed), 'external':len(external)}})
        with _open_log(path) as handle:
            _append_row(handle, row)
        obs.update(delivery='prepared' if prepared else 'observed', observation_log={'status':'recorded'}, usage_feedback=feedback)
    except Exception as error:
        feedback.update(status='unavailable', diagnostic={'code':'DELIVERY_BINDING_UNAVAILABLE','message':str(error)})
        obs.update(delivery='observed', observation_log={'status':'unavailable'}, usage_feedback=feedback)
    return ContextPacket(packet.evidence_json, _canonical(obs), packet._chunk_snapshot)


def _strict_emitter(root):
    """Load the existing strict writer with every filesystem binding on this root."""
    root = Path(root).resolve()
    spec = importlib.util.spec_from_file_location('_orient_usage_emitter',
        Path(__file__).resolve().parents[1]/'tropo-emit-event.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.VAULT_ROOT = root
    module.EVENTS_DIR = root/'vault/events'
    module.JSONL_PATH = module.EVENTS_DIR/'00-events.jsonl'
    module.SQLITE_PATH = module.EVENTS_DIR/'00-events-index.sqlite'
    module.AGENTS_DIR = root/'vault/agents'
    module.AGENT_REGISTRY = root/'.tropo-studio/registries/agent-registry.yaml'
    from lib import event_identity
    module.REBUILD_SCRIPT_PATH = root/event_identity.REBUILD_SCRIPT_REL
    module.AUTOREBUILD_COOLDOWN_PATH = root/event_identity.AUTOHEAL_COOLDOWN_REL
    return module.emit


def submit_feedback(root, *, principal, request_id, used_chunk_uids, unused_chunk_uids,
                    projection=None, strict_emitter=None):
    """Explicit feedback over an actually delivered set; unknown is never unused."""
    from lib import distiller_capture
    from lib.orient_context import ContextPacket, _canonical
    result = {'schema':'orient-feedback/1', 'request_id':request_id,
              'status':'pending', 'event_uid':None, 'diagnostic':None}
    try:
        if not isinstance(request_id, str) or not request_id:
            raise ValueError('request_id must name an observed delivery')
        path = _log_path(root, principal, projection)
        if not path.is_file():
            raise ValueError('no observed delivery for this principal/request')
        with _open_log(path) as handle:
            handle.seek(0)
            rows = [json.loads(line) for line in handle if line.strip()]
            matching = [r for r in rows if r.get('principal') == principal and r.get('request_id') == request_id]
            deliveries = [r for r in matching if r.get('event') in ('packet-prepared','packet-delivered') and 'feedback_context' in r]
            if not any(r.get('event') == 'packet-delivered' for r in matching):
                raise ValueError('packet delivery was not observed; prepared context is not delivered context')
            if len(deliveries) != 1:
                raise ValueError('delivery binding missing or ambiguous; request fresh context')
            context = deliveries[0]['feedback_context']
            blocks = context['blocks']
            ranked = [b['chunk_id'] for b in blocks]
            external = context['external_chunk_uids']
            try:
                used = distiller_capture._chunk_sequence(used_chunk_uids, 'used_chunk_uids')
                unused = distiller_capture._chunk_sequence(unused_chunk_uids, 'unused_chunk_uids')
                if set(used) & set(unused) or (set(used) | set(unused)) - set(ranked+external):
                    raise ValueError('overlapping or unknown feedback chunks')
                used_g = [c for c in used if c in ranked]
                unused_g = [c for c in unused if c in ranked]
                distiller_capture._validate_partition(ranked, used_g, unused_g)
            except ValueError as error:
                result['diagnostic'] = {'code':'FEEDBACK_INCOMPLETE_OR_INVALID', 'message':str(error)}
                _append_row(handle, _log_row(principal, 'feedback', 'feedback-pending', request_id,
                    task_uid=context['task_uid'], feedback_result=result,
                    used_chunk_uids=used_chunk_uids, unused_chunk_uids=unused_chunk_uids))
                return result
            for row in matching:
                previous = row.get('feedback_result', {})
                if previous.get('status') == 'recorded':
                    if row.get('used_chunk_uids') == list(used) and row.get('unused_chunk_uids') == list(unused):
                        return previous
                    raise ValueError('delivery already has complete feedback; request fresh context to classify again')
            # Rebuild only from the locally bound delivery metadata. Text and
            # segment claims are reconstructed through the existing source reader.
            viewer = vp.Viewer(**context['viewer'])
            checked = revalidate_chunk_manifest(root, {'viewer':context['viewer'], 'blocks':blocks},
                viewer=viewer, projection=projection, history=context['history'],
                required_uids=(context['task_uid'],) if context['task_uid'] else (),
                history_uids=context.get('history_uids', ()), _metadata_only=True)
            if checked.get('status') != 'trusted':
                result.update(status='unavailable', diagnostic=checked.get('diagnostic'))
            else:
                evidence = {'viewer':context['viewer'], 'blocks':checked['blocks'],
                            'snapshot':{'identity':context['snapshot_id']}}
                encoded = _canonical(evidence)
                packet = ContextPacket(encoded, '{}', _issue_snapshot(root, encoded))
                mapping = resolve_chunk_mapping(packet, ranked, viewer=viewer, projection=projection)
                if mapping.get('status') != 'trusted' or [r['chunk_id'] for r in mapping.get('mapping', [])] != ranked:
                    result.update(status='unavailable', diagnostic=mapping.get('diagnostic') or
                        {'code':'MAPPING_UNAVAILABLE','message':'complete trusted mapping unavailable'})
                else:
                    current = _fresh_projection(projection or vp.ViewerProjection.from_repo_root(root))
                    policy = audience_gate.load_policy(root, mount_bindings=getattr(current._audience_context,'mounts',()))
                    if policy.resolver.revision != mapping['authority_revision']:
                        raise ValueError('authority changed before feedback capture')
                    # The canonical usage reader compares source segment identities,
                    # not audience group IDs. Use the exact source derivation/installed
                    # alias for emission; only ordering translates through its verified
                    # audience binding. Mounted codes are never replaced by group UIDs.
                    segments = {r['chunk_id']:current._legacy_segment_aliases.get(r['derived_segment'], r['derived_segment'])
                                for r in mapping['mapping']}
                    audiences = {segments[r['chunk_id']]:r['segment'] for r in mapping['mapping']}
                    receipt = distiller_capture.capture_usage(context['task_uid'], principal,
                        context['snapshot_id'], 'distill', ranked, used_g, unused_g,
                        segment_of_chunk=segments,
                        resolver=_CaptureOrder(policy, audiences), strict_emitter=strict_emitter or _strict_emitter(root))
                    result.update(status='recorded', event_uid=receipt.event_uid)
            _append_row(handle, _log_row(principal, 'feedback', 'feedback-'+result['status'], request_id,
                task_uid=context['task_uid'], used_chunk_uids=list(used), unused_chunk_uids=list(unused),
                external_feedback={'used':[c for c in used if c in external], 'unused':[c for c in unused if c in external]},
                feedback_result=result))
            return result
    except Exception as error:
        result.update(status='unavailable', diagnostic={'code':str(getattr(error,'code','FEEDBACK_UNAVAILABLE')),
                                                       'message':str(error)})
        record_observation(root, principal=principal, caller='feedback', event='error',
            request_id=request_id, projection=projection, details={'diagnostic':result['diagnostic']})
        return result
