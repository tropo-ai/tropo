"""Source relation foundation for work-chain/1 (partial graph AC1).

Pure source normalization and proposed structured-edge updates. No filesystem
scanner, graph completeness claim, index, gate, lifecycle writer or acceptance
verdict. Callers supply a trusted source snapshot and retain responsibility for
visibility, target resolution, lifecycle permission and transactional writes.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
from typing import Any

from lib.relation_registry import (
    RELATION_PREDICATES, RELATION_ALIASES, SCALAR_RELATION_HOMES, HISTORICAL_RELATION_FIELDS,
    canonical_predicate, inverse_predicate, is_registered, require_registered,
)


@dataclass(frozen=True)
class RelationOrigin:
    source_uid: str
    source_revision: str
    source_locator: str
    field: str
    declared_predicate: str
    encoding: str
    written_by: Any = None
    basis: Any = None
    operation_uid: Any = None


@dataclass(frozen=True)
class SourceRelation:
    source_uid: str
    predicate: str
    target_uid: str
    registered: bool
    origins: tuple[RelationOrigin, ...]
    direction: str = 'outgoing'
    derived: bool = False

    @property
    def evidence_kind(self) -> str | None:
        if self.predicate == 'completion_record':
            return 'close_attestation_pointer'
        if self.predicate == 'cites_evidence':
            return 'supporting_evidence_pointer'
        if self.predicate in {'validated_by', 'validates'}:
            return 'historical_verification_claim'
        return None


@dataclass(frozen=True)
class RelationDiagnostic:
    code: str
    field: str
    predicate: str | None = None
    target: str | None = None


@dataclass(frozen=True)
class SourceRelations:
    source_uid: str
    source_revision: str
    relations: tuple[SourceRelation, ...]
    diagnostics: tuple[RelationDiagnostic, ...]


@dataclass(frozen=True)
class RelationshipPlan:
    proposed: dict
    changed: bool
    predicate: str
    target_uid: str


_REL_KEYS = ('predicate', 'rel', 'relation', 'type', 'kind')
_TARGET_KEYS = ('target_uid', 'uid', 'target', 'to', 'dst_uid')


def source_relations(record: Mapping, *, source_revision: str,
                     source_locator: str = '', encoding: str = 'markdown') -> SourceRelations:
    """Normalize a caller-bound source mapping, retaining every authored origin.

    Authoritative scalar fields (including explicit empty values) constrain
    structured copies of that predicate. Conflicting copies are diagnosed, not
    unioned into lifecycle truth. Unknown structured predicates remain visible
    and unregistered. Malformed relation containers/targets are diagnostic.
    """
    uid = record.get('uid')
    if not isinstance(uid, str) or not uid or not isinstance(source_revision, str) or not source_revision:
        raise ValueError('source UID and revision must be explicit nonempty strings')
    origins = {}
    diagnostics = []
    authority = {}

    def targets(value, field):
        if value is None:
            return ()
        values = [value] if isinstance(value, str) else value
        if not isinstance(values, (list, tuple)):
            diagnostics.append(RelationDiagnostic('malformed_targets', field))
            return ()
        valid = []
        for item in values:
            if isinstance(item, str) and item:
                valid.append(item)
            else:
                diagnostics.append(RelationDiagnostic('malformed_target', field))
        return tuple(valid)

    def add(predicate, target, field, metadata=None, constrained=False):
        canonical = canonical_predicate(predicate)
        if constrained and canonical in authority and target not in authority[canonical]:
            diagnostics.append(RelationDiagnostic('conflicting_structured_relation', field, canonical, target))
            return
        metadata = metadata or {}
        origin = RelationOrigin(uid, source_revision, source_locator, field, predicate, encoding,
            deepcopy(metadata.get('written_by')), deepcopy(metadata.get('basis')), deepcopy(metadata.get('operation_uid')))
        origins.setdefault((canonical, target), []).append(origin)

    # Scalar source homes have priority over every alternate representation.
    for predicate, field in SCALAR_RELATION_HOMES.items():
        if field in record:
            values = targets(record[field], field)
            authority[predicate] = values
            for target in values:
                add(predicate, target, field)
    scalar_names = tuple(RELATION_PREDICATES) + tuple(RELATION_ALIASES) + HISTORICAL_RELATION_FIELDS
    for field in scalar_names:
        if field not in record or field in SCALAR_RELATION_HOMES.values():
            continue
        for target in targets(record[field], field):
            add(field, target, field, constrained=True)
    for container_name in ('relations', 'relationships'):
        if container_name not in record:
            continue
        container = record[container_name]
        if isinstance(container, Mapping):
            for predicate, value in container.items():
                if not isinstance(predicate, str) or not predicate:
                    diagnostics.append(RelationDiagnostic('malformed_predicate', container_name))
                    continue
                field = f'{container_name}.{predicate}'
                for target in targets(value, field):
                    add(predicate, target, field, constrained=True)
        elif isinstance(container, (list, tuple)):
            for index, item in enumerate(container):
                field = f'{container_name}[{index}]'
                if not isinstance(item, Mapping):
                    diagnostics.append(RelationDiagnostic('malformed_relation', field))
                    continue
                predicates = [item[k] for k in _REL_KEYS if k in item]
                target_values = [item[k] for k in _TARGET_KEYS if k in item]
                if (not predicates or not all(isinstance(p, str) and p for p in predicates)
                    or len({canonical_predicate(p) for p in predicates}) != 1
                    or not target_values or not all(isinstance(t, str) and t for t in target_values)
                    or len(set(target_values)) != 1):
                    diagnostics.append(RelationDiagnostic('malformed_relation', field))
                    continue
                add(predicates[0], target_values[0], field, item, constrained=True)
        else:
            diagnostics.append(RelationDiagnostic('malformed_container', container_name))
    edges = tuple(SourceRelation(uid, predicate, target, is_registered(predicate), tuple(found))
                  for (predicate, target), found in sorted(origins.items()))
    return SourceRelations(uid, source_revision, edges, tuple(diagnostics))


def markdown_relations(raw: bytes, *, source_locator: str = '') -> SourceRelations:
    """Read exact caller-supplied Markdown bytes using the shared strict parser."""
    from lib.pruning_contract import parse_markdown_bytes
    snapshot = parse_markdown_bytes(raw, source_locator)
    return source_relations(snapshot.frontmatter, source_revision=hashlib.sha256(raw).hexdigest(),
                            source_locator=source_locator)


def c0_relations(record) -> SourceRelations:
    """Project an actually decoded C0 record without altering its signed bytes."""
    from lib.folder_sidecar import FolderSidecarRecord, canonical_record_bytes
    if not isinstance(record, FolderSidecarRecord):
        raise TypeError('C0 projection requires a decoded FolderSidecarRecord')
    raw = canonical_record_bytes(record)
    return source_relations(record.to_mapping(), source_revision=hashlib.sha256(raw).hexdigest(),
                            source_locator=record.payload_path, encoding='c0')


def reverse_relation(edge: SourceRelation) -> SourceRelation:
    """Derived reverse view retaining source-side provenance and direction."""
    return replace(edge, source_uid=edge.target_uid, target_uid=edge.source_uid,
                   predicate=inverse_predicate(edge.predicate) or edge.predicate,
                   direction='incoming' if edge.direction == 'outgoing' else 'outgoing',
                   derived=True)


def plan_relationship(record: Mapping, predicate: str, target_uid: str, *,
                      written_by=None, basis=None, operation_uid=None) -> RelationshipPlan:
    """Propose one canonical structured edge; never write or replace source.

    Equivalent aliases/scalars/structured entries are reused verbatim. Scalar
    home edits and derived inverse writes are deliberately outside this helper.
    Unresolved malformed/conflicting source relations require caller correction.
    """
    predicate = require_registered(canonical_predicate(predicate))
    if not isinstance(target_uid, str) or not target_uid:
        raise ValueError('target UID must be explicit')
    observed = source_relations(record, source_revision='planned-input')
    if observed.diagnostics:
        raise ValueError('source relations need correction before planning')
    proposed = deepcopy(dict(record))
    if any(e.predicate == predicate and e.target_uid == target_uid for e in observed.relations):
        return RelationshipPlan(proposed, False, predicate, target_uid)
    if predicate in SCALAR_RELATION_HOMES:
        raise ValueError(f'edit authoritative scalar field {SCALAR_RELATION_HOMES[predicate]}')
    if predicate == 'implemented_by':
        raise ValueError('implemented_by is derived on read')
    relationships = proposed.setdefault('relationships', [])
    if not isinstance(relationships, list):
        raise ValueError('structured relationship append requires a list')
    item = {'rel': predicate, 'to': target_uid}
    for key, value in (('written_by', written_by), ('basis', basis), ('operation_uid', operation_uid)):
        if value is not None:
            item[key] = deepcopy(value)
    relationships.append(item)
    return RelationshipPlan(proposed, True, predicate, target_uid)


class WorkContextError(ValueError):
    """An explicit source-context request needs correction before any write."""


def agent_identity_roots(root):
    from pathlib import Path
    import yaml
    from lib.governed_path import frontmatter_text
    from lib.boot_identity import find_activation_file
    root = Path(root)
    def front(path):
        block = frontmatter_text(path)
        row = yaml.load(block, Loader=yaml.BaseLoader) if block else None
        return row if isinstance(row, dict) else {}
    roots = {row['agent_root_uid'] for path in (root / 'vault/agents').glob('*.md')
             for row in [front(path)]
             if row.get('type') == 'agent' and row.get('agent_root_uid')}
    # _project_home also honors pointer-only legacy bindings; those roots are
    # identity infrastructure even before an agent identity record is present.
    for folder in (root / 'agents').glob('*'):
        path = find_activation_file(root, folder.name) if folder.is_dir() else None
        if path:
            row = front(path)
            if row.get('agent_root_uid'):
                roots.add(row['agent_root_uid'])
    return roots


def work_segment_lattice(root):
    from lib import audience_gate
    from lib.cross_vault_member_of import default_two_segment_lattice
    if audience_gate.cutover_active(root):
        return audience_gate.B4aLattice(audience_gate.load_policy(root))
    return default_two_segment_lattice()


def membership_segment_allows(source, target, root, *, source_path=None, lattice=None):
    """Same up-lattice classifier for membership writes and static disclosures.

    For disclosure the caller passes the project as source and member as target:
    the member must be at least as wide as the shared file's audience.
    """
    from pathlib import Path
    from lib.segment import derive_segment
    from lib.governed_path import resolve_governed_path
    from lib.cross_vault_member_of import classify_additional_edge
    segments = {}
    for row in (source, target):
        path = source_path if row is source and source_path is not None else resolve_governed_path(row['uid'], root)
        if path is None:
            raise WorkContextError('relationship source is unavailable')
        segments[row['uid']] = derive_segment(dict(row, path=str(Path(path).relative_to(root))), root)
    return classify_additional_edge(source['uid'], target['uid'], segments,
                                    lattice or work_segment_lattice(root)).legal


def require_editable_work_source(record: Mapping, path, root, *, prepared=False, home=None, imported=False):
    """Shared roadmap/project-link mutation floor, separate from visibility.

    Operational membership edits do not require ownership. Imported originals
    pass only with the explicit imported flag after the caller has validated
    the authoritative sidecar and its writable home.
    """
    from pathlib import Path
    from lib.governed_path import resolve_governed_path, parse_anchored_uid
    from lib.work_item_types import WORK_ITEM_TYPES
    path, root = Path(path), Path(root).resolve()
    uid = record.get('uid')
    if (not uid or path.is_symlink()
            or not path.resolve().is_relative_to(root / 'vault/files')):
        raise WorkContextError('work must be its own readable governed local source')
    if prepared:
        # The roadmap composes a prepare_birth result before its atomic create.
        # Only that explicit caller can pass an absent, minted source here.
        named = parse_anchored_uid(path.name)
        if path.exists() or not named or named[1] != uid:
            raise WorkContextError('prepared work source must be a fresh minted path')
    elif (not path.is_file() or resolve_governed_path(uid, root) != path
          or not path.stat().st_mode & 0o444):
        raise WorkContextError('work must be its own readable governed local source')
    if record.get('mount_uid') or record.get('source_mount_uid'):
        raise WorkContextError('mounted work is outside writable local scope')
    if record.get('type') not in WORK_ITEM_TYPES and not (imported and record.get('type') == 'external-artifact'):
        raise WorkContextError('record type is not editable work (imported artifacts require their sidecar)')
    if record.get('state') == 'archived' or record.get('status') == 'archived':
        raise WorkContextError('archived work is not editable')
    if record.get('status') == 'locked':
        raise WorkContextError('locked work is not editable')
    if uid in agent_identity_roots(root):
        raise WorkContextError('agent identity roots cannot be linked or rebound as work')
    from lib.roadmap import is_protected
    if not prepared and is_protected(uid, root):
        raise WorkContextError('protected work must retain its source bytes')
    if home is not None and not membership_segment_allows(record, home, root, source_path=path):
        raise WorkContextError('membership crosses an inadmissible audience boundary')


def dependency_reaches(start_uid: str, sought_uid: str, resolve, *,
                       predicate: str = 'depends_on', max_nodes: int = 256) -> bool:
    """Bounded outgoing source walk; missing/malformed closure is unavailable.

    No index enumeration is required to prove an outgoing reachability fact.
    Every referenced node in the selected closure must resolve from source;
    exceeding the bound never becomes a successful absence/cycle check.
    """
    pending, seen = [start_uid], set()
    while pending:
        uid = pending.pop()
        if uid == sought_uid:
            return True
        if uid in seen:
            continue
        if len(seen) >= max_nodes:
            raise WorkContextError('relationship scope incomplete: traversal limit reached')
        seen.add(uid)
        record = resolve(uid)
        if record is None:
            raise WorkContextError('relationship ancestor is unavailable')
        found = source_relations(record, source_revision='source-preflight')
        if found.diagnostics:
            raise WorkContextError(f'relationship scope unavailable: malformed relations on {uid}')
        pending.extend(e.target_uid for e in found.relations if e.predicate == predicate)
    return False


def plan_work_context(record: Mapping, *, home_uid: str | None, inbox_uids,
                      dependencies, resolve, producer_uid: str) -> dict:
    """Plan explicit home/dependencies only; native caller owns target policy.

    Replace recognized intake parents, preserving every other existing parent.
    Dependencies append through the one idempotent relationship planner. This
    does not infer organization from release placement or change lifecycle.
    """
    proposed = deepcopy(dict(record))
    uid = str(proposed['uid'])
    if source_relations(proposed, source_revision='planned-input').diagnostics:
        raise WorkContextError('source relationships need correction before changing context')
    if home_uid:
        if home_uid == uid:
            raise WorkContextError('work cannot be its own home')
        if dependency_reaches(home_uid, uid, resolve, predicate='member_of'):
            raise WorkContextError('requested home introduces a membership cycle')
        parents = proposed.get('member_of') or []
        if isinstance(parents, str):
            parents = [parents]
        if not isinstance(parents, list) or any(not isinstance(p, str) for p in parents):
            raise WorkContextError('member_of needs correction before changing home')
        revised = []
        for parent in parents:
            target = home_uid if parent in inbox_uids else parent
            if target not in revised:
                revised.append(target)
        if home_uid not in revised:
            revised.append(home_uid)
        if revised != parents:
            proposed['member_of'] = revised
    for dependency in dict.fromkeys(dependencies):
        if dependency == uid:
            raise WorkContextError('work cannot depend on itself')
        current = source_relations(proposed, source_revision='planned-input')
        existing = any(e.predicate == 'depends_on' and e.target_uid == dependency for e in current.relations)
        if not existing and dependency_reaches(dependency, uid, resolve):
            raise WorkContextError(f'dependency {dependency} introduces a dependency cycle')
        proposed = plan_relationship(proposed, 'depends_on', dependency,
            written_by=producer_uid, basis='tropo-roadmap --depends-on').proposed
    if source_relations(proposed, source_revision='planned-output').diagnostics:
        raise WorkContextError('requested context conflicts with authored source relations')
    return proposed


def patch_context_text(text: str, before: dict, after: dict) -> str:
    """Edit only member_of and append new relationship items; preserve prose.

    PyYAML node marks locate the existing values. Existing relationship bytes
    are never dumped again. Membership comments are retained beside the new
    list; unrelated frontmatter and body bytes are left exactly as supplied.
    """
    import json
    import re
    import yaml
    from lib.pruning_contract import parse_markdown_bytes
    snapshot = parse_markdown_bytes(text.encode('utf-8'))
    header = snapshot.frontmatter_text
    parsed = yaml.compose(header)
    nodes = {key.value: value for key, value in parsed.value}
    edits = []
    for field in ('member_of', 'relationships'):
        if before.get(field) == after.get(field):
            continue
        value = after[field]
        node = nodes.get(field)
        if node is None:
            rendered = yaml.safe_dump({field: value}, sort_keys=False, allow_unicode=True).rstrip()
            edits.append((len(header), len(header), '\n' + rendered))
            continue
        if field == 'relationships':
            prior = before.get(field, [])
            if not isinstance(prior, list) or value[:len(prior)] != prior:
                raise WorkContextError('Existing relationships need correction; no context was applied.')
            added = value[len(prior):]
            if node.flow_style:
                tail = ', '.join(json.dumps(item, ensure_ascii=False) for item in added)
                at = node.end_mark.index - 1
                edits.append((at, at, (', ' if prior else '') + tail))
            else:
                rendered = yaml.safe_dump(added, sort_keys=False, allow_unicode=True)
                rendered = ''.join(' ' * node.start_mark.column + line if line.strip() else line
                                   for line in rendered.splitlines(keepends=True))
                at = node.end_mark.index
                if at and header[at - 1] != '\n':
                    rendered = '\n' + rendered
                edits.append((at, at, rendered))
        else:
            # Keep comments outside scalar token ranges; '#' inside a quoted
            # scalar is data, not an authored comment to move.
            start, end = node.start_mark.index, node.end_mark.index
            scalar_ranges = [(t.start_mark.index, t.end_mark.index) for t in yaml.scan(header)
                             if isinstance(t, yaml.tokens.ScalarToken)]
            comments = []
            for match in re.finditer(r'#[^\n]*', header[start:end]):
                at = start + match.start()
                if not any(a <= at < b for a, b in scalar_ranges):
                    comments.append(match.group())
            rendered = json.dumps(value, ensure_ascii=False)
            # PyYAML permits an indentless block sequence after `member_of:`.
            # Its first '-' starts at column zero; a replacement flow value
            # needs indentation on that continuation line to remain a value.
            if not getattr(node, 'flow_style', True) and node.start_mark.column == 0:
                rendered = '  ' + rendered
            if comments:
                rendered += '\n' + ''.join('  ' + c + '\n' for c in comments)
            elif header[start:end].endswith('\n'):
                rendered += '\n'
            edits.append((start, end, rendered))
    for start, end, replacement in sorted(edits, reverse=True):
        header = header[:start] + replacement + header[end:]
    result = '---\n' + header + '\n---\n' + snapshot.body.decode('utf-8')
    parsed_after = parse_markdown_bytes(result.encode('utf-8')).frontmatter
    if parsed_after != after:
        raise WorkContextError('Context patch could not preserve source fields; nothing was applied.')
    return result



def plan_implementation_links(record: Mapping, *, resolve, producer_uid: str,
                              required: bool = False) -> dict:
    """Reconcile explicit intent before native ignition; no inferred brief or verdict."""
    uid = record.get('uid')
    explicit = 'implementation_brief_uids' in record
    declared = record.get('implementation_brief_uids') if explicit else record.get('references_cycle_brief')
    if explicit and not isinstance(declared, list):
        raise WorkContextError('implementation_brief_uids must be an explicit list (including [] for none)')
    if not explicit and declared is None:
        declared = []
    elif not explicit and isinstance(declared, str):
        declared = [declared] if declared.strip() else []
    if not isinstance(declared, list) or any(not isinstance(u, str) or not u.strip() for u in declared):
        raise WorkContextError('implementation intent must name readable brief/task UIDs')
    targets = list(dict.fromkeys(declared))
    found = source_relations(record, source_revision='lock-input')
    if found.diagnostics:
        raise WorkContextError('source relationships need correction before lock')
    existing = {e.target_uid for e in found.relations if e.predicate == 'implements'}
    # An absent compatibility input does not revoke historical authored intent.
    # A supplied explicit/default list, including [], is the complete declaration.
    has_declaration = explicit or bool(record.get('references_cycle_brief'))
    if has_declaration and existing - set(targets):
        raise WorkContextError(f'implementation intent {targets!r} conflicts with existing implements '
                               f'{sorted(existing)!r}; make both authored declarations agree')
    if not has_declaration:
        targets = sorted(existing)
    for target in targets:
        if target == uid:
            raise WorkContextError('a dev-spec cannot implement itself')
        other = resolve(target)
        if other.get('type') not in {'design-brief', 'task'}:
            raise WorkContextError(f'implementation target {target} is not a design-brief or task')
    if required:
        primary = record.get('references_cycle_brief')
        if not isinstance(primary, str) or not primary.strip():
            raise WorkContextError('work-chain/1 needs references_cycle_brief naming its primary design-brief')
        if resolve(primary).get('type') != 'design-brief':
            raise WorkContextError(f'work-chain/1 primary {primary} must be a design-brief')
        if not targets:
            raise WorkContextError('work-chain/1 cannot ignite an empty implementation chain; declare implementation_brief_uids')
    proposed = deepcopy(dict(record))
    for target in targets:
        proposed = plan_relationship(proposed, 'implements', target, written_by=producer_uid,
            basis='implementation_brief_uids' if explicit else 'references_cycle_brief').proposed
    return proposed


# ---------------------------------------------------------------------------
# The graph criterion — §352 "One grammar, one evaluator" (AC11).
#
# Extend the runtime's string-prefix criterion dispatch with EXACTLY three
# criteria and no arbitrary expressions:
#
#     graph: work-chain/1 activation
#     graph: work-chain/1 close
#     graph: work-chain/1 freeze
#
# This module parses and evaluates them as a PURE function of a source view the
# caller gathers. It performs no I/O, reads no index, and returns no acceptance
# authority — §352's evaluator "returns the existing verdict/rationale/
# substrate-state shape plus structured facts, source revisions, deficiencies and
# repair choices", and `pipeline_obligations.resolve_obligation(kind="criterion")`
# ALONE maps that into dispositions.
#
# Why parsing is separated from evaluating: §352 requires that an unknown graph
# version or a missing subject binding be "unsatisfied with a specific
# diagnostic, never passed as prose or swallowed by the ordinary DSL". A single
# function that returned None for both "not mine" and "mine but malformed" would
# hand `graph: work-chain/2 activation` to the DSL branch, where it would be read
# as prose and quietly fail open. `parse_graph_criterion` therefore answers three
# distinct states, and the runtime must route on the difference.
# ---------------------------------------------------------------------------

#: The only graph contract version this evaluator speaks.
GRAPH_CRITERION_VERSION = 'work-chain/1'

#: The three phases §352 defines. Nothing else is a graph criterion.
GRAPH_CRITERION_PHASES = ('activation', 'close', 'freeze')

#: Every graph criterion begins with this token.
GRAPH_CRITERION_PREFIX = 'graph:'


@dataclass(frozen=True)
class GraphCriterion:
    """A parsed graph criterion, or a named reason it cannot be evaluated."""
    criterion: str
    version: str | None
    phase: str | None
    recognized: bool          # the prefix is `graph:` — this criterion is OURS
    evaluable: bool           # version and phase are both known
    diagnostic: str | None    # why not, when evaluable is False


def parse_graph_criterion(criterion: str) -> GraphCriterion | None:
    """Parse one criterion. `None` means "not a graph criterion" — use the DSL.

    Any other return means the criterion is OURS, and the ordinary DSL must not
    see it, whether or not it turned out to be evaluable.
    """
    text = (criterion or '').strip()
    if not text.startswith(GRAPH_CRITERION_PREFIX):
        return None
    body = text[len(GRAPH_CRITERION_PREFIX):].strip()
    parts = body.split()
    if len(parts) != 2:
        return GraphCriterion(
            criterion=criterion, version=None, phase=None, recognized=True, evaluable=False,
            diagnostic=(f'malformed graph criterion {text!r}: expected '
                        f'"graph: {GRAPH_CRITERION_VERSION} <{"|".join(GRAPH_CRITERION_PHASES)}>"'))
    version, phase = parts
    if version != GRAPH_CRITERION_VERSION:
        return GraphCriterion(
            criterion=criterion, version=version, phase=phase, recognized=True, evaluable=False,
            diagnostic=(f'unknown graph contract version {version!r}; this evaluator speaks '
                        f'only {GRAPH_CRITERION_VERSION}. Unsatisfied rather than passed as prose.'))
    if phase not in GRAPH_CRITERION_PHASES:
        return GraphCriterion(
            criterion=criterion, version=version, phase=phase, recognized=True, evaluable=False,
            diagnostic=(f'unknown graph phase {phase!r}; expected one of '
                        f'{", ".join(GRAPH_CRITERION_PHASES)}'))
    return GraphCriterion(criterion=criterion, version=version, phase=phase,
                          recognized=True, evaluable=True, diagnostic=None)


def evaluate_graph_criterion(criterion: str, *, subject: Mapping | None,
                             source_revision: str | None = None,
                             close_receipt_present: bool | None = None,
                             freeze_binding: Mapping | None = None) -> dict:
    """Evaluate one graph criterion against a caller-gathered source view.

    Returns the runtime's existing criterion shape — `criterion`, `verdict`,
    `rationale`, `substrate_state_at_check` — plus `facts`, `deficiencies` and
    `repair_choices`, as §352 requires.

    `verdict` is one of pass / fail / error, matching `evaluate_criterion`'s
    existing vocabulary so `pipeline_obligations` needs no new disposition.

    A MISSING SUBJECT IS `fail`, NOT `error`, and the distinction is load-bearing:
    §352 says a missing subject binding is "unsatisfied", and unsatisfied is a
    verdict about the world. `error` is reserved for a criterion this evaluator
    cannot read at all, which is a statement about the criterion.
    """
    parsed = parse_graph_criterion(criterion)
    if parsed is None:
        return {'criterion': criterion, 'verdict': 'error',
                'rationale': 'not a graph criterion; this evaluator should not have been called',
                'substrate_state_at_check': None, 'facts': {}, 'deficiencies': ['not-a-graph-criterion'],
                'repair_choices': []}
    if not parsed.evaluable:
        return {'criterion': criterion, 'verdict': 'fail', 'rationale': parsed.diagnostic,
                'substrate_state_at_check': None, 'facts': {'version': parsed.version,
                                                            'phase': parsed.phase},
                'deficiencies': ['unevaluable-graph-criterion'],
                'repair_choices': [f'declare one of: graph: {GRAPH_CRITERION_VERSION} '
                                   f'{{{"|".join(GRAPH_CRITERION_PHASES)}}}']}

    facts: dict[str, Any] = {'version': parsed.version, 'phase': parsed.phase}
    if source_revision:
        facts['source_revision'] = source_revision

    if subject is None:
        return {'criterion': criterion, 'verdict': 'fail',
                'rationale': (f'graph {parsed.phase} criterion has no subject binding; the caller '
                              'gathered no source view, so the chain cannot be read'),
                'substrate_state_at_check': None, 'facts': facts,
                'deficiencies': ['missing-subject-binding'],
                'repair_choices': ['bind the criterion to the dev-spec whose chain it constrains']}

    if parsed.phase == 'activation':
        primary = subject.get('references_cycle_brief')
        chain = subject.get('implementation_brief_uids')
        facts['references_cycle_brief'] = primary
        facts['implementation_brief_uids'] = list(chain) if isinstance(chain, (list, tuple)) else chain
        missing = []
        if not (isinstance(primary, str) and primary.strip()):
            missing.append('references_cycle_brief')
        if not chain:
            missing.append('implementation_brief_uids')
        if missing:
            return {'criterion': criterion, 'verdict': 'fail',
                    'rationale': (f'work-chain/1 activation is unsatisfied: {", ".join(missing)} '
                                  'is missing, so the spec does not name what it implements'),
                    'substrate_state_at_check': facts, 'facts': facts,
                    'deficiencies': [f'missing-{m}' for m in missing],
                    'repair_choices': [f'declare {m} on the dev-spec' for m in missing]}
        return {'criterion': criterion, 'verdict': 'pass',
                'rationale': (f'work-chain/1 activation satisfied: primary brief {primary} and an '
                              f'implementation chain of {len(facts["implementation_brief_uids"])}'),
                'substrate_state_at_check': facts, 'facts': facts,
                'deficiencies': [], 'repair_choices': []}

    if parsed.phase == 'close':
        # §370: closure is a POSTCONDITION. Before it exists the honest answer is
        # "pending", which this vocabulary spells `fail` — never a pass, and never
        # an error, because nothing is wrong with the criterion or the subject.
        facts['close_receipt_present'] = close_receipt_present
        if close_receipt_present:
            return {'criterion': criterion, 'verdict': 'pass',
                    'rationale': 'work-chain/1 close satisfied: a canonical close receipt exists',
                    'substrate_state_at_check': facts, 'facts': facts,
                    'deficiencies': [], 'repair_choices': []}
        return {'criterion': criterion, 'verdict': 'fail',
                'rationale': ('work-chain/1 close is a postcondition and no canonical close receipt '
                              'exists yet; pending, not failed-on-the-merits'),
                'substrate_state_at_check': facts, 'facts': facts,
                'deficiencies': ['close-postcondition-pending'],
                'repair_choices': ['run the terminal close; this criterion passes from its receipt']}

    # freeze
    facts['freeze_binding'] = dict(freeze_binding) if freeze_binding else None
    if not freeze_binding:
        return {'criterion': criterion, 'verdict': 'fail',
                'rationale': ('work-chain/1 freeze is unsatisfied: no ordered per-member graph '
                              'binding was captured at the release lock'),
                'substrate_state_at_check': facts, 'facts': facts,
                'deficiencies': ['missing-freeze-binding'],
                'repair_choices': ['capture graph_contract_version and the ordered member binding '
                                   'at plan_release_lock']}
    return {'criterion': criterion, 'verdict': 'pass',
            'rationale': 'work-chain/1 freeze satisfied: an ordered per-member graph binding is present',
            'substrate_state_at_check': facts, 'facts': facts,
            'deficiencies': [], 'repair_choices': []}


# ---------------------------------------------------------------------------
# The five work questions — §274 / §286 (AC7).
#
#     §274: An agent given a small task should find what the task SERVES, what
#     it NEEDS, what IMPLEMENTS it, what EVIDENCE supports completion and what
#     SUPERSEDED earlier work.
#
#     §286: A metadata-only work-context view returns the five questions with
#     directional paths, source IDs/revisions, relationship origin,
#     completion-evidence classification and clearly labelled unknowns.
#
# The inputs already existed: `source_relations` returns typed edges each
# carrying a `RelationOrigin` with source uid, revision, locator, field and the
# predicate as declared. Nothing composed them, so an agent asking "what does
# this serve?" had to read bodies. That gap is what this closes — the data was
# never missing, the composition was.
#
# PURE, and the purity is a contract, not an implementation detail: AC7 requires
# "no unrequested body reads", so this takes an already-parsed record and opens
# nothing. A test watches `builtins.open` while it runs.
#
# UNKNOWNS ARE ANSWERS. A question with no edge returns `unknown: True` with a
# reason, never an omitted key. §274 calls this "truthful limits": silence and
# "no such relation" are the two states this contract exists to keep apart, and
# a reader that cannot tell them apart will infer the wrong one — usually the
# flattering one.
# ---------------------------------------------------------------------------

#: The five questions, in the contract's own order and wording (§274).
WORK_QUESTIONS = ('serves', 'needs', 'implements', 'evidence', 'superseded')

#: Which canonical predicates answer each question. A question may be answered
#: by more than one predicate — `evidence` is both supporting evidence and a
#: completion record, and §286 asks for them classified, not merged away.
WORK_QUESTION_PREDICATES: dict[str, tuple[str, ...]] = {
    'serves': ('member_of',),
    'needs': ('depends_on',),
    'implements': ('implements',),
    'evidence': ('cites_evidence', 'completion_record', 'validated_by'),
    'superseded': ('superseded_by', 'supersedes'),
}


def work_context_view(record: Mapping, *, source_revision: str) -> dict:
    """Answer the five work questions from metadata alone.

    Returns `{question: answer}` for every question in `WORK_QUESTIONS`, always
    all five. Each answer carries its `origin` (source uid and revision), the
    directional `targets` it found, and either `unknown: True` with a reason or
    the edges that answered it.

    `limits` carries anything the reader could not stand behind — malformed
    relationship containers surface here as diagnostics rather than being
    silently dropped, because a dropped edge and an absent edge look identical
    to every downstream reader.
    """
    uid = str(record.get('uid') or '') or None
    read = source_relations(record, source_revision=source_revision)

    by_predicate: dict[str, list[SourceRelation]] = {}
    for edge in read.relations:
        by_predicate.setdefault(edge.predicate, []).append(edge)

    limits = [
        {'code': d.code, 'field': d.field, 'predicate': d.predicate, 'target': d.target}
        for d in read.diagnostics
    ]

    view: dict[str, Any] = {}
    for question in WORK_QUESTIONS:
        predicates = WORK_QUESTION_PREDICATES[question]
        edges = [e for p in predicates for e in by_predicate.get(p, ())]
        origin = {'source_uid': uid, 'source_revision': source_revision}
        if not edges:
            view[question] = {
                'question': question,
                'predicates_searched': list(predicates),
                'targets': [],
                'unknown': True,
                # The REASON matters as much as the flag: "nothing declared" and
                # "declared but unreadable" are different worlds, and `limits`
                # tells the caller which one it is in.
                'why': (f'no {" / ".join(predicates)} edge is declared on '
                        f'{uid or "this record"}'),
                'origin': origin,
            }
            continue
        view[question] = {
            'question': question,
            'predicates_searched': list(predicates),
            'targets': [
                {
                    'uid': e.target_uid,
                    'predicate': e.predicate,
                    'direction': e.direction,
                    'registered': e.registered,
                    'derived': e.derived,
                    # §286's "completion-evidence classification" — None for the
                    # questions where it does not apply, never invented.
                    'evidence_kind': e.evidence_kind,
                    'origins': [
                        {
                            'source_uid': o.source_uid,
                            'source_revision': o.source_revision,
                            'source_locator': o.source_locator,
                            'field': o.field,
                            'declared_predicate': o.declared_predicate,
                            'encoding': o.encoding,
                            'written_by': o.written_by,
                            'basis': o.basis,
                        }
                        for o in e.origins
                    ],
                }
                for e in edges
            ],
            'unknown': False,
            'origin': origin,
        }

    view['limits'] = limits
    view['questions'] = list(WORK_QUESTIONS)
    return view
