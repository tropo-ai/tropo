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
from lib import open_work  # the one answer to "is this open work?" (f0154d5d9753); no private status set here
from lib import work_item_types as wit  # the one answer to "what counts as board work?" (f0158e31abd9)
from lib.orient_stage_c import StudioBodyReader
from lib.original_access import for_viewer
from lib import pruning_contract as pc, segment, work_graph
from lib import leaked_plants  # one rule for "a leaked test plant", read by the rebuild too (f015c532bd56)

SCHEMA = 'orient-boot-baseline/1'
SCOPE = 'visible-owned-open-work-and-declared-work-dependencies/2'
#: What the inventory does NOT follow a declared edge into, by where the target
#: lives (Argus A184's ruling as director on f015f142e521 item 4, 2026-09-19:
#: "the inventory's subject is the agent's WORK, and a file being governed does
#: not make it work"). These are read at boot by name from their own paths; the
#: body reader has no home for them, and following them is why every executive
#: inventory in this Studio read `partial` and the endpoint comparison never ran.
#: His condition: the exclusion is DECLARED in the inventory, never silent.
EXCLUDED_BY_DESIGN = (('.tropo/', 'kernel file'), ('.tropo-studio/', 'studio config or memory entry'),
                      ('docs/', 'canonical document'), ('vault/tools/', 'tool script'))
# THREE JOBS, THREE NAMED SETS (f0158e31abd9, ruled by argus-a191 2026-09-20).
# One tuple used to serve all three, and narrowing it for one would have
# silently changed the other two — the same one-fact-many-readers shape this
# file's ownership predicate was just cured of.
#
#   BOARD_TYPES   what lands on an agent's board. `project` is OUT (it is the
#                 container, 215 of them); `idea` and `bug` are OUT (zero
#                 records each — a filter entry that never matched anything).
#   FOLLOW_TYPES  what a declared dependency is followed INTO. Containers are
#                 included on purpose: a board item may legitimately depend on
#                 its project, and dropping that would prune real edges.
#
# WORK_TYPES stays as the FOLLOW set so `_excluded_class` keeps its exact
# behaviour for projects; only board selection narrows.
BOARD_TYPES = wit.BOARD_TYPES
FOLLOW_TYPES = wit.BOARD_TYPES | wit.CONTAINER_TYPES | wit.COUNTED_SEPARATELY
WORK_TYPES = tuple(sorted(FOLLOW_TYPES))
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


_FRONTMATTER_BY_DIGEST = {}


def _frontmatter(raw):
    """The strict front matter of these exact bytes, parsed once per distinct content.

    One boot walks its scope four times: two captures, each certified by a
    second walk. The strict parser costs about 6 ms a record and the same bytes
    always parse to the same mapping, so a repeat walk pays for a hash, not a
    parse (task f015f142e521: 8,928 parses were 24% of a 148-second boot). A
    changed file has different bytes and is parsed; a failed parse is never
    held, so it fails the same way every time.
    """
    digest = _hash(raw)
    if digest not in _FRONTMATTER_BY_DIGEST:
        _FRONTMATTER_BY_DIGEST[digest] = pc.parse_markdown_bytes(raw).frontmatter
    return dict(_FRONTMATTER_BY_DIGEST[digest])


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


def _excluded_class(row):
    """Why a declared dependency is not inventoried, or None when it is followed.

    Work is followed wherever it is filed: the type decides before the path does
    (sa.skeptic 176, finding 2: a task under docs/ must not be excluded by its
    folder). Only non-work in the named homes is left out.
    """
    if row.get('type') in WORK_TYPES:
        return None
    path = str(row.get('path') or '')
    if path and '/' not in path:
        return 'root document'
    return next((name for prefix, name in EXCLUDED_BY_DESIGN if path.startswith(prefix)), None)


def _skipped(diagnostics, uid, stage, error):
    """Name one record withheld from the inventory, with its reason.

    Warn-safe (deb77758): a record that fails to read, parse or resolve is a
    per-record diagnostic, never a refusal of every other record in scope.
    A skip that is not named here would be a silent gate. Returns the reason, so
    the caller can list the record as withheld (f01559e62309).
    """
    reason = f'skipped at {stage}: {type(error).__name__}: {error}'
    diagnostics.append(f'record {uid} {reason}')
    return reason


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
    # The agent registry (dev-spec f01505ef93d0 C3): an agent the shipped skill made has no
    # party_uid and no unified entry; its row under agents: is its identity. This is the
    # registry rule of tropo-check-events.py resolve_identity, taken whole so the two readers
    # cannot disagree (test_shipped_first_generation_path.PrincipalForOwnAgent holds them
    # equal): user_agents before agents, rows in file order; a row matches by its name,
    # stripped and lower-cased, or by a path containing /<slug>/; the first matching row whose
    # key is 8- or 12-hex wins, with no ambiguity check. An unreadable registry falls through.
    # A registry that does not parse (a YAML error, or a top level that is not a mapping) also
    # falls through to the same refusal, raised from the parse error (Argus's ruling
    # f015259786f4 item 2); check-events' own handler does not catch it yet (task f01529b87857).
    import re
    import yaml
    from lib import fast_yaml
    name_lower = agent.strip().lower()
    try:
        registry = fast_yaml.safe_load(
            (root / '.tropo-studio/registries/agent-registry.yaml').read_text()) or {}
        if not isinstance(registry, dict):
            raise yaml.YAMLError(f'the agent registry top level is a {type(registry).__name__}, '
                                 f'not a mapping')
        for section in ('user_agents', 'agents'):
            rows = registry.get(section) or {}
            if not isinstance(rows, dict):
                continue
            for key, row in rows.items():
                if not isinstance(row, dict):
                    continue
                name = str(row.get('name') or '').strip().lower()
                path = str(row.get('path') or row.get('activation-file')
                           or row.get('activation_file') or '').lower()
                if name == name_lower or f'/{name_lower}/' in path:
                    if re.fullmatch(r'[0-9a-f]{8}(?:[0-9a-f]{4})?', str(key)):
                        return str(key)
    except yaml.YAMLError as exc:
        raise ValueError('agent principal unavailable; repair the existing agent identity') from exc
    except (OSError, ValueError, TypeError):
        pass
    raise ValueError('agent principal unavailable; repair the existing agent identity')


def _unindexed_message(root, unindexed, known_count) -> str:
    """Every unindexed owned source, in one message, each with the cure that fits it
    (f015c532bd56 item 5): one pass, where the first-only raise named one file per run and
    cost Orpheus O40 two boots to find two (the record's 'It recurred')."""
    plants, sources = [], []
    for relative, fm, audience in unindexed:
        uid = fm.get('uid')
        described = (f'{relative} (uid {uid!r}, owner {fm.get("owner")!r}, '
                     f'type {fm.get("type")!r}, audience {audience!r})')
        if leaked_plants.is_leaked_plant(root, relative, fm):
            plants.append(f'{described}: untracked and a test fixture, so recycle it with '
                          f'`{leaked_plants.recycle_cure(uid)}` and never index it')
        else:
            cure = (f'python3 vault/tools/tropo-rebuild-index.py --only {uid}'
                    if uid else 'tropo-rebuild-index.py --only <its uid>')
            sources.append(f'{described}: run `{cure}`')
    parts = []
    if sources:
        parts.append(
            f'new owned source is not indexed ({len(sources)}): ' + '; '.join(sources) + '. '
            f'Each is on disk and absent from the trusted derivation manifest ({known_count} '
            f'source entries). A plain --apply is not the cure: it refuses the whole run while '
            f'any derivation input moves, and says so only on stderr. If --only does not clear '
            f'one, report its path (f015c532bd56).')
    if plants:
        parts.append(f'leaked test plant, not indexed and never to be ({len(plants)}): '
                     + '; '.join(plants) + ' (f015467d0a8f).')
    return ' '.join(parts)


def _scope_records(root, agent, principal, projection, viewer, include_uids=(), excluded=None,
                   withheld=None, followed=None):
    """The records in scope. `withheld` collects {uid: reason} for every record skipped by
    name; `followed` collects {target: followers} for every declared hop taken."""
    withheld = {} if withheld is None else withheld
    # Strict surfaces certify enumeration; current bodies are captured separately.
    all_rows = index_surfaces.load_index_records(root, include_archive=True,
        require_complete_union=True)
    manifest = index_surfaces.load_trusted_derivation_manifest(root)
    identities = [row['uid'] for name in ('00-index.jsonl','00-archive-index.jsonl')
                  for row in index_surfaces.read_jsonl_strict(root/'vault'/name)]
    if len(identities) != len(set(identities)):
        raise ValueError('conflicting source identities in current/archive indexes')
    # WHO IS THIS AGENT — built by the shared resolver, not here (f01577646714,
    # ruled by argus-a191 2026-09-20). This used to be a private set, and
    # tropo-studio-status.py built its own a different way (split on the first
    # '-' instead of enumerating births). Two readers, one fact, two strategies.
    # They happened to agree on the live index when measured; the resolver is
    # what stops them diverging the first time an owner names a generation that
    # never existed. `principal` is a party UID, not a name.
    owners = open_work.identities(
        agent,
        party_uid=principal,
        generations=[birth['gen'] for birth in lifecycle_target.rows(root/'agents'/agent/'lineage.jsonl')
                     if birth.get('t') == 'born'])
    by_uid = {row['uid']: row for row in all_rows}
    visible = set(oc._visible(projection, viewer, by_uid))
    rows = {uid: by_uid[uid] for uid in visible}
    # The index may not silently omit newly authored work for this agent.
    rebuild = _module('tropo-rebuild-index')
    known_paths = {path for kind, path, mode, digest in manifest if kind == 'source'}
    visible_segments = projection.visible_segments(viewer)
    if not visible_segments.ok:
        raise ValueError('current authority unavailable')
    unindexed = []   # ONE PASS (f015c532bd56 item 5): every offender, never only the first
    for path in rebuild._canonical_source_paths_on_disk(root):
        relative = path.relative_to(root).as_posix()
        if relative not in known_paths and path.suffix == '.md':
            fm = boot_identity.parse_frontmatter(path.read_text())
            derived = segment.derive_segment({**fm, 'path':relative}, root)
            audience = projection._legacy_segment_aliases.get(derived, derived)
            if (audience in visible_segments.value
                    and open_work.in_scope(fm, owners, open_work.EITHER)
                    and fm.get('type') in WORK_TYPES):
                # NAME THE SUBJECT — f015c532bd56. This raised a cure with no
                # subject, and it cost two Talos generations an hour between
                # them: both were told in good faith that the index was stale,
                # both ran the named rebuild (6,562 records, 0 parse failures),
                # and both got the identical message back. A finding that cannot
                # say WHICH record it means cannot be acted on, and
                # `unavailable` is indistinguishable, to every reader of this
                # packet, from "this agent genuinely has no work".
                #
                # Every fact the condition just used goes into the message, so
                # the next occurrence diagnoses itself instead of needing a
                # replication that — measured on the primary tree, deliberately
                # broadened past this check's own narrowing — finds ZERO
                # candidates and cannot reproduce the raise at all.
                # THE CURE, MEASURED (argus-a195, 2026-09-26): on the primary tree a
                # full `--apply` left this exact condition in place, and
                # `--only <that uid>` cleared it at once. So the message leads
                # with the command that worked, for the record it just named.
                # talos-t100 found why (f015c532bd56): a plain --apply never skips
                # a file; it refuses the WHOLE run while any derivation input moves,
                # and says so only on stderr.
                unindexed.append((relative, fm, audience))
    if unindexed:
        raise ValueError(_unindexed_message(root, unindexed, len(known_paths)))
    # Ownership/state are current source facts, not a stale index assignment.
    pointers = StudioBodyReader(root, root/'vault/files', rows)
    diagnostics = []
    for uid, row in tuple(rows.items()):
        if row.get('type') not in WORK_TYPES:
            continue
        try:
            path = pointers.source_path(uid)
            _, raw = _read(root, path)
            current = _frontmatter(raw)
            if str(current.get('uid')) != uid:
                raise ValueError('indexed work identity changed; rebuild the composed index')
            derived = segment.derive_segment({**row, **current}, projection._graph.vault_root(uid))
        except Exception as error:
            # Ownership of an unreadable record is unknown: withhold it, name it.
            rows.pop(uid)
            withheld[uid] = _skipped(diagnostics, uid, 'scope source', error)
            continue
        permitted = projection.visible_segments(viewer)
        if not permitted.ok:
            raise ValueError('current authority unavailable')
        audience = projection._legacy_segment_aliases.get(derived, derived)
        if audience not in permitted.value:
            # MAKE THE SKIP EMIT (f0158e31abd9, talos-t88 2026-09-20). This popped
            # silently while its sibling three lines up names every record it
            # withholds. Found by measuring the residue between this packet and
            # tropo-studio-status after both were put on shared predicates: they
            # agreed on 64 of 65 records, and the one that differed was dropped
            # here with nothing said. A record can vanish from an agent's own
            # ASSIGNED work and the packet reports no work missing — which is the
            # state this file already refuses to be in one branch above ("a
            # finding that cannot say WHICH record it means cannot be acted on").
            #
            # The FILTER is unchanged and this is deliberately not a policy
            # change: whether an agent's own assigned work should be segment
            # filtered at all is a contract question, filed separately. Only the
            # silence is cured here.
            rows.pop(uid)
            _skipped(diagnostics, uid, 'scope audience',
                     ValueError(f'derived audience {audience!r} is not in this viewer\'s '
                                f'permitted segments {sorted(permitted.value)!r}; the record '
                                f'is withheld from the packet, not absent from the Studio'))
            continue
        rows[uid] = {**row, **current}
    # Open means lib/open_work.is_open (f0154d5d9753, slice 5 of v1.100): archived state, or a
    # closed status including superseded, shipped, recycled and both spellings of cancelled. The
    # private tuple this replaced read superseded and recycled records as open and could not see
    # `canceled`; moved by metis-g140 2026-09-19 at argus-a187's census, before/after counts on
    # three executives' boots recorded on that task.
    # TWO BLOCKS, NOT A UNION (argus-a191's ruling on f01577646714, 2026-09-20).
    # `owned` keeps its exact meaning — ADDITIVE, never a redefinition, because
    # every existing reader of open_work answers "what did I request?" with it.
    # `assigned` is the new second question: what must this agent BUILD. They
    # carry different actions, which is why one list cannot serve both: owned-and
    # -assigned-elsewhere means chase or unblock it and do NOT build it, because
    # building collides with the assignee.
    def _work(row):
        # BOARD selection, deliberately narrower than FOLLOW_TYPES.
        return wit.is_board_work(row) and open_work.is_open(row)
    owned = {uid for uid, row in rows.items()
             if _work(row) and open_work.in_scope(row, owners, open_work.OWNER)}
    assigned = {uid for uid, row in rows.items()
                if _work(row) and open_work.in_scope(row, owners, open_work.ASSIGNED)}
    # Both blocks are followed for dependencies: work assigned to this agent is
    # work it will open, and its declared dependencies are as load-bearing as an
    # owned record's. Before this, an assigned record reached the packet only if
    # something owned happened to point at it.
    wanted = owned | assigned | (set(include_uids) & set(rows))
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
        for edge in relations.relations:
            if not (edge.registered and edge.target_uid in rows):
                continue
            reason = _excluded_class(rows[edge.target_uid])
            if reason is None:
                wanted.add(edge.target_uid)
                if followed is not None:
                    followed.setdefault(edge.target_uid, set()).add(uid)
            elif edge.target_uid not in wanted and excluded is not None:
                # (A uid asked for by name is already wanted, so it is followed and not listed here.)
                excluded[edge.target_uid] = reason
    return ({uid: rows[uid] for uid in sorted(wanted)}, sorted(owned),
            sorted(diagnostics), sorted(assigned))


def _lock_holder(root):
    """Who holds the index lock, as far as the lock file and `ps` can say."""
    import subprocess
    try:
        text = (Path(root)/index_surfaces.INDEX_LOCK_RELATIVE_PATH).read_text().strip()
        pid = text.split(':', 1)[1].strip() if text.startswith('pid:') else ''
        if not pid.isdigit():
            return 'an unnamed holder'
        command = subprocess.run(['ps', '-p', pid, '-o', 'command='], capture_output=True, text=True,
                                 timeout=2).stdout.strip()
        return f'pid {pid}' + (f' ({command[:160]})' if command else ' (no longer running)')
    except Exception:
        return 'an unnamed holder'


def capture_inventory(root, agent, principal, *, include_uids=(), projection=None, wait_seconds=3):
    # Same lock as native source/index writers, read-only: no transaction repair.
    # A busy writer is a bounded unavailable capture, never a lifecycle gate, and
    # the capture that gives up names who it waited for (task f015f142e521 item 3).
    try:
        with index_surfaces.index_write_lock(Path(root), timeout_seconds=wait_seconds, recover=False):
            return _capture_inventory_locked(root, agent, principal, include_uids=include_uids, projection=projection)
    except index_surfaces.IndexLockTimeout as error:
        # "Names", not "held by": the lock file carries the pid of whoever last
        # took the file lock, which is the holder in every case but a same-process
        # thread wait, where it is the previous one (sa.skeptic 175, finding 5).
        raise index_surfaces.IndexLockTimeout(f'{error}; the lock file names {_lock_holder(root)}') from error


def _capture_inventory_locked(root, agent, principal, *, include_uids=(), projection=None):
    """No bodies retained. Completeness is scoped and requires trusted enumeration."""
    root = Path(root).resolve()
    projection = projection or vp.ViewerProjection.from_repo_root(root)
    viewer = vp.Viewer(principal_uid=principal)
    excluded, withheld, followed = {}, {}, {}
    records, roots, diagnostics, assigned_roots = _scope_records(
        root, agent, principal, projection, viewer, include_uids, excluded, withheld, followed)
    # One authority accessor for capture, re-check and delivery (f0156e8eb805):
    # standalone mode reads 'standalone'; a damaged footprint keeps today's
    # typed refusal and this diagnostic.
    try:
        authority = projection.authority_revision()
    except Exception:
        raise ValueError('current authority unavailable')
    permitted = projection.visible_segments(viewer)
    if not permitted.ok:
        raise ValueError('current authority unavailable')
    reader = StudioBodyReader(root, root/'vault/files', records,
                             original_access=for_viewer(root, projection, viewer))
    inventory, captures, skipped = {}, {}, set()
    for uid, row in records.items():
        try:
            source = reader.source(uid)
            pointer = reader.source_path(uid)
            pointer_path, pointer_raw = _read(root, pointer)
            current = _frontmatter(pointer_raw)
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
            withheld[uid] = _skipped(diagnostics, uid, 'inventory source', error)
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
            withheld[uid] = _skipped(diagnostics, uid, 'inventory namespace', error)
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
    if refreshed.authority_revision() != authority:
        raise ValueError('authority changed during capture')
    again, again_roots, _, again_assigned = _scope_records(root, agent, principal, refreshed, viewer, include_uids)
    # The re-check covers BOTH blocks. Adding a second scope without adding it
    # here would leave assigned work uncertified while owned work is certified —
    # a guard that silently covers less than the thing it guards.
    if set(again) != set(records) or again_roots != roots or again_assigned != assigned_roots:
        raise ValueError('scope changed during capture')
    # Delivered roots are the owned records actually captured; each withheld
    # one is named in diagnostics, so partial is never mistaken for complete.
    return dict(status='partial' if diagnostics else 'complete', scope=SCOPE, work_types=list(WORK_TYPES),
                roots=[uid for uid in roots if uid not in skipped],
                # ADDITIVE (f01577646714, argus-a191): `roots` keeps its exact
                # meaning — records this agent OWNS — because every existing
                # reader answers "what did I request?" with it. `assigned_roots`
                # is the second question, what this agent must BUILD.
                assigned_roots=[uid for uid in assigned_roots if uid not in skipped],
                declared_uids=list(include_uids),
                principal=principal, authority_revision=authority, sources=inventory,
                # "Complete" means complete over this declared scope, and the
                # scope says what it leaves out: a reader can tell a whole
                # inventory from a narrowed one.
                excluded_by_design=dict(
                    rule='a declared dependency is followed only into work; kernel files, canonical documents, '
                         'tool scripts, studio config and memory entries, and root documents are read by name '
                         'at boot and are not inventoried',
                    count=len(excluded), classes=sorted(set(excluded.values())),
                    uids={uid: excluded[uid] for uid in sorted(excluded)}),
                diagnostics=sorted(diagnostics), captured_at=datetime.now(timezone.utc).isoformat(),
                # f01559e62309: a record skipped by name is left out of BOTH endpoints. A diagnostic
                # no skip accounts for is a gap with no name, and nothing is compared over one.
                withheld={uid: withheld[uid] for uid in sorted(withheld)},
                gaps=sorted(set(diagnostics) - {f'record {uid} {why}' for uid, why in withheld.items()}),
                followed={uid: sorted(f for f in followed[uid] if f in inventory or f in withheld)
                          for uid in sorted(followed) if uid in inventory})


def _comparable(inventory):
    """Whole, or short only of records it names (f01559e62309). Never over an unnamed gap."""
    if inventory.get('status') == 'complete':
        return True
    return (inventory.get('status') == 'partial' and inventory.get('gaps') == []
            and bool(inventory.get('withheld')) and bool(inventory.get('sources')))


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
            if any(old.get(k) != v for k, v in binding.items()) or not _comparable(old.get('inventory', {})):
                raise ValueError('existing create-only baseline has incompatible binding')
            current = capture_inventory(root, agent, principal)
            # What changes how the baseline will be read: which records were withheld and at which stage,
            # and, where the stored one says, which were assigned and who led to whom. An older complete
            # baseline says neither, and is held only to what it does say.
            keys = ['scope','roots','declared_uids','principal','authority_revision','sources']
            keys += [k for k in ('assigned_roots','followed') if k in old['inventory']]
            comparable = lambda value: {**{k:value.get(k) for k in keys},
                'withheld': {uid: why.split(':', 1)[0] for uid, why in (value.get('withheld') or {}).items()}}
            if not _comparable(current) or comparable(current) != comparable(old['inventory']):
                raise ValueError('orphan baseline is no longer current; preserved as unavailable')
            return dict(status='captured', path=str(path.relative_to(root)), sha256=_hash(path.read_bytes()))
        # A baseline is written once, at a retirement, and never again: it waits
        # as long as a boot's first capture does, so a colleague booting in the
        # same minute cannot cost it (sa.skeptic 175, finding 4).
        inventory = capture_inventory(root, agent, principal, wait_seconds=20)
        if not _comparable(inventory):
            # Withheld records are listed in the baseline; an unnamed gap, or nothing readable, is not.
            raise ValueError('scoped inventory partial; baseline not written: '
                             + '; '.join((inventory.get('gaps') or inventory.get('diagnostics', []))[:3]))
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


def _withheld_endpoints(old, current):
    """What cannot be compared: (records either side withheld; records one side reached only through
    one of those; records whose delta is reported but not certain, because a withheld record may
    also declare them)."""
    withheld = set(old.get('withheld') or ()) | set(current.get('withheld') or ())
    through, unsure = set(), set()
    # Only a record skipped while scoping has its declared dependencies unread; one skipped at
    # capture was still followed, so what it no longer leads to really did leave.
    unread = [{uid for uid, why in (side.get('withheld') or {}).items() if why.startswith('skipped at scope')}
              for side in (old, current)]
    for present, absent, missing in ((old, current, unread[1]), (current, old, unread[0])):
        roots = set(present.get('roots') or ()) | set(present.get('assigned_roots') or ()) | set(present.get('declared_uids') or ())
        for uid in set(present['sources']) - set(absent['sources']) - set(absent.get('withheld') or ()):
            followers = set((present.get('followed') or {}).get(uid) or ())
            if 'followed' not in present and missing & set(present['sources']):
                # A baseline written before `followed` cannot say who led to this one.
                raise ValueError('a withheld record may have led to others, and this baseline does not say which')
            if followers and followers <= missing and uid not in roots:
                through.add(uid)
            elif followers & missing:
                unsure.add(uid)
    if unread[0] & unread[1]:
        # Unread on both sides, so neither says what it declares: any arrival or departure may be its.
        unsure |= (set(old['sources']) ^ set(current['sources'])) - withheld - through
    return withheld, through, unsure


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
        if not _comparable(old) or not _comparable(current) or old['scope'] != current['scope'] or old['principal'] != current['principal']:
            raise ValueError('endpoints are not complete/comparable')
        visible = projection.visible_segments(viewer)
        if not visible.ok:
            raise ValueError('current authority unavailable')
        before = {uid: row for uid, row in old['sources'].items() if row['audience'] in visible.value}
        after = {uid: row for uid, row in current['sources'].items() if row['audience'] in visible.value}
        # f01559e62309: what either side withheld is out of both, so it never reads as removed or added.
        withheld, through, unsure = _withheld_endpoints(old, current)
        for uid in set(withheld) | through:
            before.pop(uid, None)
            after.pop(uid, None)
        # If the old UID still exists but its current authority hides it, omit
        # both endpoints. Revocation is never a source removal.
        admitted = set(oc._visible(projection, viewer, before))
        removed_unknown = {uid for uid in set(before)-admitted if not projection._graph.has_node(uid)}
        before = {uid: row for uid, row in before.items() if uid in admitted}
        with sqlite3.connect(f"file:{root/'vault/00-index.sqlite'}?mode=ro", uri=True) as connection:
            rows = oc._records(connection, frozenset(before))
        original_access = for_viewer(root, projection, viewer)
        reader = StudioBodyReader(root, root/'vault/files', rows, original_access=original_access)
        for uid in tuple(before):
            if original_access.withheld(uid, rows[uid]):
                before.pop(uid)
                after.pop(uid, None)
                continue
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
        delta = dict(status='complete', semantics='source endpoints; entering scope is not creation',
                    entered_scope=sorted(set(after)-set(before)), left_scope=sorted(set(before)-set(after)),
                    changed=sorted(uid for uid in set(before)&set(after) if any(before[uid].get(k)!=after[uid].get(k)
                        for k in ('namespace','revision_sha256','metadata_sha256','locator'))))
        if not withheld:
            return delta
        # What this capture withheld is already named in its diagnostics. Anything known only
        # from the baseline is named only while the viewer may still see it; otherwise it is left
        # out without a trace, like any revoked record, so not even a count tells it existed.
        named = set(current.get('withheld') or ())
        earlier = (withheld | through | unsure) - named
        if earlier:
            shown = projection.filter_visible_uids(tuple(sorted(earlier)), viewer)
            if not shown.ok:
                raise ValueError('current authority unavailable')
            named |= set(shown.value)
        if not named & withheld:
            return delta
        return {**delta, 'status': 'partial', 'withheld': sorted(named & withheld),
                'followed_only_through_withheld': sorted(named & through),
                # Reported above, but whether a withheld record also declares it is unknown.
                'may_also_follow_from_withheld': sorted(named & unsure),
                'reason': f'partial: {len(named & withheld)} withheld (named); compared over the rest'}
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


#: How a successor must read the predecessor's scratch receipt (Argus A196, event 1512,
#: condition 6): it is a list of places at retire, never a state census.
SCRATCH_LABEL = 'places at retire; run tropo-scratch.py for state'


def predecessor_scratch(root, predecessor_gen, predecessor):
    """The predecessor's scratch places from its retire line's receipt, sha-checked (f0158eb7bc6f).

    A receipt nobody reads is a declared primitive with no caller, so the boot packet
    reads it. It says which places existed at retire; it says nothing about whether
    each is clean, pushed or how big, and the label says so."""
    root = Path(root).resolve()
    if not predecessor_gen:
        return {'status': 'no-predecessor'}
    ref = (predecessor or {}).get('scratch_receipt')
    if not isinstance(ref, dict):
        return {'status': 'not-recorded',
                'reason': 'the predecessor retirement row carries no scratch_receipt'}
    if ref.get('status') != 'captured':
        return {'status': 'unavailable', 'reason': 'recorded at retire as unavailable: '
                + str(ref.get('reason') or ref.get('status'))}
    try:
        path, raw = _read(root, ref['path'])
    except (OSError, KeyError, ValueError) as error:
        return {'status': 'unavailable', 'reason': f"receipt {ref.get('path')} unreadable: {error}"}
    if _hash(raw) != ref.get('sha256'):
        return {'status': 'unavailable',
                'reason': f"receipt {ref['path']} does not match the sha256 on the retire line; not used"}
    try:
        receipt = json.loads(raw)
    except ValueError as error:
        return {'status': 'unavailable', 'reason': f"receipt {ref['path']} is not JSON: {error}"}
    return {'status': 'available', 'label': SCRATCH_LABEL, 'path': str(path.relative_to(root)),
            'sha256': ref['sha256'], 'measured': receipt.get('measured'),
            'not_measured': receipt.get('not_measured'), 'state_from': receipt.get('state_from'),
            'places': receipt.get('places') or []}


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
    scratch = predecessor_scratch(root, predecessor_gen, predecessor)
    try:
        # The open work comes from this capture, so it waits out an ordinary
        # index write (a single-record rebuild takes seconds); the re-check
        # below keeps the short wait, because giving up there costs nothing
        # the agent reads.
        current = capture_inventory(root, agent, principal, projection=projection, wait_seconds=20)
    except Exception as error:
        current = dict(status='unavailable', reason=str(error), roots=[], diagnostics=[str(error)])
    # C4 f01591b39b87 contract item 3: the ONE eligibility set for the boot's activity,
    # each half from one named source. The packet takes it as read_context_activity's
    # inputs, and current_boot carries it, so bounded_boot_view renders from the same
    # sets rather than recomputing them (the rendered rows and the inputs cannot drift).
    addressed, unreadable_agents = _addressed_uids(root, agent, principal)
    activity_scope = dict(work=sorted(set(current.get('roots') or []) | set(current.get('assigned_roots') or [])),
                          addressed=sorted(addressed), unreadable_agent_records=unreadable_agents)
    packet = oc.assemble_packet(root, question='current open work for ' + agent, principal=principal,
        include_uids=current.get('roots', []), k=k, body_budget=body_budget, projection=projection, viewer=viewer,
        ranking_time=ranking_time, activity_scope=activity_scope)
    if current['status'] in ('complete', 'partial'):
        # Warn-safe (deb77758, f015cb737702; task f015f142e521 item 3). In a
        # folder several agents share, another agent saving a record or holding
        # the index lock while this packet assembles is ordinary, and refusing
        # the whole packet for it names no irreversible harm: on 2026-09-19 it
        # failed three of eight runs in one hour, each after 44 to 148 seconds.
        # The packet is delivered and says what it could not certify. Nothing
        # is certified on it: the endpoint below compares complete inventories
        # only, and a retirement baseline is a separate capture.
        stable_fields = ('scope','roots','declared_uids','principal','authority_revision','sources','withheld','gaps')
        try:
            rechecked = capture_inventory(root, agent, principal)
            moved = [key for key in stable_fields if current.get(key) != rechecked.get(key)]
            unverified = ('inventory changed while the packet was assembled (' + ', '.join(moved)
                          + '); run orient again for a settled view') if moved else None
        except Exception as error:
            unverified = f'inventory could not be re-checked before delivery: {type(error).__name__}: {error}'
        if unverified:
            current = {**current, 'status': 'unverified',
                       'diagnostics': sorted([*(current.get('diagnostics') or []), unverified])}
    # The endpoint is the source-level delta between the predecessor's
    # retirement baseline and this boot's inventory. Name the missing side.
    if not predecessor_gen:
        comparison = dict(status='no-predecessor', reason='first generation; no fictional comparison')
    elif letter['status'] != 'available':
        comparison = dict(status='unavailable', reason='predecessor letter unavailable; the baseline is bound to it',
                          semantics='source endpoints; not intervening history')
    elif not _comparable(current):
        comparison = dict(status='unavailable', reason=f"current inventory {current['status']}; endpoints compare only when every gap is a named record",
                          semantics='source endpoints; not intervening history')
    else:
        comparison = compare_endpoints(root, agent, predecessor or {}, letter, current, projection, viewer)
    evidence = packet.evidence
    # A ROOT WITH NO INVENTORY ROW IS A SILENT LOSS — name it (f0158e31abd9).
    # Both blocks below are built by FILTERING `evidence['inventory']`, which is
    # scoped upstream by the packet builder, while `roots`/`assigned_roots` come
    # from `capture_inventory`. When the two disagree the record simply is not
    # there, and the packet reports no work missing: `inventory_scope.roots` says
    # 39 while the block shows 38, and nothing connects those numbers.
    #
    # MEASURED: found as the one-record residue between this packet and
    # tropo-studio-status after both were put on shared predicates — they agreed
    # on 64 of 65, and f015ba8d5022 (a p1 task ASSIGNED to the booting agent) was
    # the one that differed. It is in `assigned_roots` and absent from the
    # inventory rows, so it never reached the block.
    #
    # This names the loss rather than curing it: whether the packet's inventory
    # scope should cover assigned work is a contract question, filed separately.
    # Counted for BOTH blocks, not just the one that exposed it — open_work has
    # the identical shape and is only passing today because its roots happen to
    # be covered.
    _rows_present = {row['uid'] for row in evidence['inventory']}
    _work_diagnostics = []  # appended to the canonical diagnostics list below, never a second copy
    for _label, _key in (('open_work', 'roots'), ('assigned_work', 'assigned_roots')):
        _lost = sorted(set(current.get(_key) or []) - _rows_present)
        if _lost:
            _work_diagnostics.append(
                f'{_label}: {len(_lost)} scoped root(s) have no inventory row and are '
                f'absent from the block: {_lost}. They are IN this agent\'s work and '
                f'NOT rendered here; the packet inventory is scoped upstream of '
                f'capture_inventory (f0158e31abd9).')
    evidence['current_boot'] = dict(agent=agent, generation=identity['gen'], identity_basis=identity['identity_basis'],
        open_work=[{**row, 'source':current.get('sources',{}).get(row['uid'])} for row in evidence['inventory'] if row['uid'] in current.get('roots',[])],
        # The two blocks carry DIFFERENT ACTIONS: open_work is what this agent
        # requested and may be waiting on someone else for; assigned_work is
        # what it must build. Before this, assigned_work did not exist and a p1
        # task assigned to the booting agent was invisible in its own packet.
        assigned_work=[{**row, 'source':current.get('sources',{}).get(row['uid'])}
                       for row in evidence['inventory'] if row['uid'] in current.get('assigned_roots',[])],
        predecessor_generation=predecessor_gen, letter=letter, predecessor_scratch=scratch,
        soul=boot_identity.resolve_soul(root, agent).to_dict(),
        memory=dict(agent=str(memory_surfaces.agent_index(root, agent)), studio=str(memory_surfaces.studio_index(root))),
        endpoint=comparison, current_inventory_status=current['status'],
        # roots and sources are counted here so an EMPTY inventory that reads
        # `complete` cannot be mistaken for a whole one (sa.skeptic 176, finding 4).
        inventory_scope=dict(scope=current.get('scope'), roots=len(current.get('roots') or []),
                             sources=len(current.get('sources') or {}),
                             excluded_by_design=current.get('excluded_by_design')),
        inventory_identity=_hash(_json({k:current.get(k) for k in ('scope','roots','declared_uids','principal','authority_revision','sources')}).encode()),
        authority_revision=current.get('authority_revision'),
        diagnostics=(list(current.get('diagnostics') or ([] if current['status'] == 'complete' else [current.get('reason')]))
                     + _work_diagnostics),
        working_position=_working_position(root, agent),
        activity_scope=activity_scope)
    encoded = _json(evidence)
    return oc.ContextPacket(encoded, packet.observations_json, orient_usage._issue_snapshot(root, encoded))


#: How many working-list rows the boot block carries (v1.102 slice f015ead18727,
#: contract item 9); the rest are counted and the cut is stated.
WORKING_POSITION_CAP = 20


def _working_position(root, agent):
    """The boot block: this agent's unfinished working-list rows, from the ONE shared
    reader (`list_rows.open_position`), so boot, the work page and recovery cannot
    disagree about what comes next. Before it, only compaction recovery read the
    list; a fresh generation's packet carried no next action at all (case 1
    baseline, boards/talos/v1102/case1-baseline.md). Never raises into boot: a
    reader failure is an `unavailable` block that says why."""
    try:
        from lib import list_rows
        # f0155821f22d: the rows this generation and its predecessor wrote come first, so a long list's cap cannot cut them.
        position = list_rows.open_position(Path(root), agent, cap=WORKING_POSITION_CAP,
                                           recent_since=list_rows.recent_window_start(Path(root), agent))
    except Exception as error:  # noqa: BLE001 — boot must not fail on this block
        return dict(outcome='unavailable', rows=[], reason=f'{type(error).__name__}: {error}'[:300])
    if position.get('omitted'):
        position['cut'] = (f"{position['omitted']} more unfinished row(s) not shown; read them with "
                           f"python3 vault/tools/tropo-list.py show {position.get('uid')}")
    position['source'] = 'lib/list_rows.open_position: rows from the list file, records from source front matter, judgments and provenance from the committed stream files'
    return position


#: What the bounded view keeps of a working-position row. Everything else a full row
#: carries is withheld (today the two basis TOKENS, which are long, and `basis_changes`
#: already names what differs); the full packet carries all of it.
WORKING_POSITION_ROW_FIELDS = ('item_id', 'item_rank', 'item_status', 'item_text', 'item_why',
                               'item_depends_on', 'item_record', 'record', 'record_closed',
                               'basis_state', 'basis_changes', 'provenance')


def _lean_position(position, text_chars):
    """The bounded view's working-position block: every row, fewer fields per row.

    `row_fields_withheld` is DERIVED from the rows, never a hand list: every key a full row
    carries that the view does not keep, in the rows' own key order. A field the position
    reader adds later is then reported withheld with no second edit here (argus-a202, RA4:
    spec A f0151830c105 adds item_note, item_evidence and item_handle to the full rows)."""
    if not isinstance(position, dict):
        return position
    rows, withheld = [], []
    for row in position.get('rows') or []:
        lean = {k: row[k] for k in WORKING_POSITION_ROW_FIELDS if k in row}
        withheld += [k for k in row if k not in WORKING_POSITION_ROW_FIELDS and k not in withheld]
        if isinstance(lean.get('item_text'), str) and len(lean['item_text']) > text_chars:
            lean['item_text'] = lean['item_text'][:text_chars] + '…'
        rows.append(lean)
    return {**position, 'rows': rows, 'row_fields_withheld': withheld}


BOUNDED_VIEW = 'orient-boot-bounded/2'  # /2: letter text, chunk uid lists and row bookkeeping withheld (f015f142e521)
#: The four values `current_inventory_status` can take, each with the one cause
#: that produces it, stated in the packet itself so a reader never has to guess
#: which happened (argus-a185's condition on adopting the source-changed path).
INVENTORY_STATUS_MEANINGS = {
    'complete': 'every owned open record and every followed dependency was captured; the scope block says what was excluded by design',
    'partial': 'the capture ran, and at least one record in scope was withheld; each is named in diagnostics with its reason',
    'unavailable': 'the first capture could not run at all (the index lock was held past the wait, or the capture raised); the open work is missing and the diagnostic says why',
    'unverified': 'the capture ran and delivered, but the re-check before delivery could not confirm it: a source changed while the packet assembled, or the lock was held at the re-check; the diagnostic says which',
}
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
    refs = list(row.get('record_refs') or ())
    if len(refs) > ref_cap:
        row['record_refs'] = refs[:ref_cap]
        row['record_refs_total'] = len(refs)
    return row


OPEN_WORK_FIELDS = ('uid', 'title', 'type', 'status', 'path')
#: What the view withholds from a row and from the packet, named once so the
#: view can say so. The full packet keeps all of it.
OPEN_WORK_WITHHELD = ('rank', 'relation', 'source', 'ranking evidence')


def _lean_work(row, root=None):
    """One open-work row as a booting agent reads it: what it is and where it is.

    The path is relative to the Studio root, so it opens from the agent's own
    working folder and costs no bytes for a prefix every row shares. A row whose
    source home did not resolve says so; a resolved one does not repeat it.
    Rows arrive in rank order; rank, relation, the source revision and the
    ranking evidence stay in the full packet (task f015f142e521: 33 KB of a
    90 KB view was this bookkeeping, 500 bytes a row).
    """
    lean = {field: row[field] for field in ('uid', 'title', 'type', 'status') if field in row}
    locator = row.get('locator')
    if locator and root is not None:
        try:
            locator = Path(locator).relative_to(root).as_posix()
        except ValueError:
            pass  # outside the Studio root: the locator is already the honest answer
    lean['path'] = locator
    if row.get('source_home_status') not in (None, 'resolved'):
        lean['source_home_status'] = row['source_home_status']
    return lean


def _lean_letter(letter):
    """The letter's identity, never a second copy of its text.

    The boot reads the predecessor's letter from its file before it reaches
    this packet; the packet's job is to say which file is the ACTUAL letter
    (lineage field, else the transfers folder) and the digest it had.
    """
    if not isinstance(letter, dict) or 'text' not in letter:
        return letter, 0
    lean = {key: value for key, value in letter.items() if key != 'text'}
    lean['text_withheld'] = 'read the file at `path`; the full packet carries the text'
    return lean, len(letter['text'] or '')


def _lean_observations(observations):
    """Delivery facts as they are; chunk uid lists become their counts."""
    if not isinstance(observations, dict):
        return observations, 0
    lean, withheld = dict(observations), 0
    feedback = observations.get('usage_feedback')
    if isinstance(feedback, dict):
        slim = {}
        for key, value in feedback.items():
            if key.endswith('_chunk_uids') and isinstance(value, list):
                slim[key[:-len('_uids')] + '_count'] = len(value)
                withheld += len(value)
            else:
                slim[key] = value
        lean['usage_feedback'] = slim
    return lean, withheld


def bounded_boot_view(root, packet, *, open_work_cap=120, diagnostic_cap=50, pending_cap=20, recent_cap=30,
                      text_chars=500, ref_cap=12):
    """The boot step's readable view of one delivered boot packet.

    A projection of the packet already delivered and recorded, never a second
    capture, cut to what a booting agent reads (v2, task f015f142e521: v1 was
    90 KB for 66 rows, past what one Read call returns). `current_boot` keeps
    every field but two: an open-work row is what it is and where it is, and
    the letter is its path and digest, not a second copy of text the boot has
    already read from that file. Chunk uid lists in the observations become
    counts. Activity is a capped window addressed to this agent or about its
    open work: unanswered requests first at any age (answered-state, not
    watermark), then newest first since the predecessor's birth. Every cap and
    projection reports what it withheld; nothing is dropped silently. The full
    packet stays the default output for its readers.
    """
    root = Path(root).resolve()
    evidence = packet['evidence']
    full_boot = evidence['current_boot']
    work_rows = full_boot.get('open_work') or []
    assigned_rows = full_boot.get('assigned_work') or []
    diagnostics = full_boot.get('diagnostics') or []
    letter, letter_chars = _lean_letter(full_boot.get('letter'))
    observations, chunk_uids = _lean_observations(packet.get('observations'))
    boot = {**full_boot, 'open_work': [_lean_work(row, root) for row in work_rows[:open_work_cap]],
            # The bounded view is what BOOT reads. A block the full packet
            # carries and this view drops is invisible exactly where it was
            # needed — which is how the defect this fixes stayed unseen.
            'assigned_work': [_lean_work(row, root) for row in assigned_rows[:open_work_cap]],
            'diagnostics': diagnostics[:diagnostic_cap], 'letter': letter,
            'working_position': _lean_position(full_boot.get('working_position'), text_chars)}
    activity = evidence.get('activity') or {}
    principal = evidence['viewer']['principal_uid']
    scope = full_boot.get('activity_scope')
    if isinstance(scope, dict):
        # C4 f01591b39b87: the sets the packet was assembled with, never recomputed here.
        addressed, unreadable = set(scope.get('addressed') or ()), list(scope.get('unreadable_agent_records') or ())
        work = set(scope.get('work') or ())
    else:  # a packet from before C4 carries no scope: derive it the way this view always did
        addressed, unreadable = _addressed_uids(root, full_boot['agent'], principal)
        work = {row['uid'] for row in work_rows} | {row['uid'] for row in assigned_rows}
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
                        'blocks, the letter text, chunk uid lists, open-work rank, relation, source revision and '
                        'ranking evidence, and activity outside the window. Activity is boot-scoped in both: the '
                        'full boot packet also holds only events about this agent\'s work or addressed to it, plus '
                        'their correlated replies (C4 f01591b39b87), so it adds no activity from outside that scope',
            current_boot=dict(open_work_total=len(work_rows), open_work_returned=len(boot['open_work']),
                              # Counted and NAMED, so an empty assigned block reads as
                              # 'nothing is assigned to you' and never as 'this view does
                              # not carry that' (f015fd3a22e7: ask what it prints when it
                              # SUCCEEDS). open_work is what you requested; assigned_work
                              # is what you must build.
                              assigned_work_total=len(assigned_rows),
                              assigned_work_returned=len(boot['assigned_work']),
                              block_meanings=dict(
                                  open_work='records this agent OWNS: requested by it, possibly built by someone else',
                                  assigned_work='records ASSIGNED to this agent: what it must build'),
                              inventory_status=full_boot.get('current_inventory_status'),
                              inventory_status_meanings=dict(INVENTORY_STATUS_MEANINGS),
                              open_work_fields=list(OPEN_WORK_FIELDS), open_work_withheld=list(OPEN_WORK_WITHHELD),
                              open_work_order='rank order, best first',
                              diagnostics_total=len(diagnostics), diagnostics_returned=len(boot['diagnostics']),
                              # Named here so an absent block can never read as "nothing next".
                              working_position_outcome=(full_boot.get('working_position') or {}).get('outcome', 'not in packet'),
                              working_position_open=(full_boot.get('working_position') or {}).get('open_count'),
                              working_position_returned=len((full_boot.get('working_position') or {}).get('rows') or [])),
            omitted=dict(inventory_rows=len(inventory), blocks=len(evidence.get('blocks') or []),
                         open_work_rows=len(work_rows) - len(boot['open_work']),
                         assigned_work_rows=len(assigned_rows) - len(boot['assigned_work']),
                         diagnostics=len(diagnostics) - len(boot['diagnostics']),
                         letter_text_chars=letter_chars, chunk_uids=chunk_uids,
                         activity_events=len(events) - min(len(pending), pending_cap) - min(len(recent), recent_cap),
                         activity_events_meaning='the packet\'s activity events (total_count) less the pending and '
                                                 'recent rows shown: events outside the window, over its caps, or '
                                                 'older than its start')),
        'evidence': {
            'schema_version': evidence.get('schema_version'),
            'current_boot': boot,
            'activity': dict(status=activity.get('status'), reason=activity.get('reason'),
                scope=activity.get('scope'), scope_meaning=activity.get('scope_meaning'),
                total_count=activity.get('count'),
                total_count_meaning='every event in the packet\'s activity: on the boot path, the boot-scoped '
                                    'events and their correlated replies, before this window selects and caps',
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
        'observations': observations,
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
        authority_revision=boot['authority_revision'],
        inventory_identity=boot['inventory_identity'],
        # What was delivered, said as it was: a receipt for an unverified or
        # partial inventory says so (sa.skeptic 175, finding 7).
        inventory_status=boot.get('current_inventory_status'),
        delivered_at=datetime.now(timezone.utc).isoformat(), observed_reads=False, use=None)
    letter = boot['letter']
    if letter.get('status') == 'available':
        record['source_revisions'][str(root/letter['path'])] = letter['sha256']
    path = _delivery_path(root, boot['agent'], boot['generation'])
    _carry_bound_view(root, path, record)
    lifecycle_target.atomic_write(path, _json(record))
    return record


def _carry_bound_view(root, path, record):
    """A packet rerun is a SECOND WRITER of this record (f01592f200c8, A209's pre-gate review 4).

    `tropo-orient.py --boot --packet --bounded` is the command every non-delivered line names, and
    it builds no view: written over a view-bound record it dropped the `view` block, so a degraded
    or unavailable view then read `delivered`. It now carries the bound view forward when that
    view is still on disk exactly as it was bound (same sha256 and schema): the `view` block, the
    build time, the packet request id of the build, and the revisions of every source the view
    read, as they were when it was built (a later change to one of them still reads `stale`).
    A view that changed, vanished or is of another schema is not carried: the record then says
    nothing about a view, which is visible, never a clean line over a view nobody checked."""
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    view = old.get('view') if isinstance(old, dict) else None
    if not isinstance(view, dict) or any(old.get(k) != record.get(k) for k in ('root', 'agent', 'generation')):
        return
    try:
        bound = hashlib.sha256((Path(root) / str(view.get('path'))).read_bytes()).hexdigest()
    except OSError:
        return
    if bound != view.get('sha256') or view.get('schema') != _view_schema():
        return
    record['view'] = dict(view)
    for key in ('built_at', 'packet_request_id', 'run_journal'):
        if key in old:
            record[key] = old[key]
    revisions = old.get('source_revisions') or {}
    for source in view.get('sources') or []:
        if source in revisions:
            record['source_revisions'][source] = revisions[source]


def _view_schema():
    from lib import boot_view
    return boot_view.SCHEMA


#: What a delivery record binds, in place of a sha256, for a source the boot view could not take bytes
#: from (A209's pre-gate review 9, corrected evt 2134): a source that was not there, or one that exists
#: but whose bytes could not be read at all. Its later appearance or repair moves it.
ABSENT_WITNESS = 'absent'
UNREADABLE_WITNESS = 'unreadable'

#: The one command that builds a boot packet. Every delivery result that is not
#: `delivered` carries it, filled in, so the agent reading the line can act on it.
RERUN_COMMAND = 'python3 vault/tools/tropo-orient.py --boot --as {agent} --generation {generation} --view'

#: The fields of a delivery record that must match the world for `delivered`, in the
#: order a `stale` result names them. Source paths follow, from the record's own keys.
_MATCHED_FIELDS = ('inventory_identity', 'authority_revision')

#: What a `stale` line says when only the agent's own work or its sources moved.
ORDINARY_STALE = ("information, not a failure: this agent's work or its sources changed after the packet "
                  "was built, which is ordinary once it claims work during its boot; the boot already read "
                  "its packet, so rerun only for a current view")


def ensure_boot_delivery(root, agent, generation=None, completed=True):
    """The delivery record's state, read and compared; it never builds a packet.

    C4 f01591b39b87 AC1. This used to take "one bounded recovery" on any mismatch:
    it ran the UNBOUNDED `tropo-orient.py --boot --packet` under a 30 s cap, which on
    this Studio took 42 s and 26 MB (f015664dc168), so the report read "unavailable:
    timed out" for live generations, and it handed back a payload no reader used
    (review 202 confirmed boot_reads was the only production caller). Now there is no
    packet assembly and no orient subprocess here, and `recovery_attempted` is always
    False. The result is one of:

    - `delivered`: the record matches this Studio root, agent and generation, and its
      inventory identity, authority revision and every source digest match the world;
    - `stale`: the record exists and `moved` names each field that differs: `root`
      (a record written for another Studio root), `inventory_identity`,
      `authority_revision`, and each source path, from the record's own keys.
      `stale (inventory_identity)` is the ordinary Group 5 line once an agent claims
      work during its boot: information, never a failure, and when only the agent's work
      or its sources moved the result carries a `note` saying exactly that;
    - `absent`: there is no record for this target;
    - `unavailable`, with its reason: the target cannot be resolved, the record cannot
      be read, or the inventory capture could not run. A held index lock is its own
      named cause (`cause: index-lock-held`), with the lock and its holder in the
      reason; it is never read as absent or stale.

    Every result but `delivered` carries `rerun`: the command that builds the packet.
    `completed` is passed through to lifecycle_target.resolve unchanged. The default
    keeps its meaning of a complete boot; only a caller that runs inside the boot it
    reports on (the closing boot-read report, before Agent Active is written) passes
    False (task f015f15fbdd4).
    """
    root = Path(root).resolve()
    # f01592f200c8 AC10: once the record has been read, its boot view's status and degraded
    # sections ride on EVERY result, so no report line reads clean over a degraded view.
    view = {}

    def result(status, **fields):
        out = dict(status=status, **fields)
        if status != 'delivered':
            out['rerun'] = RERUN_COMMAND.format(agent=agent, generation=generation or '<generation>')
        if view:
            out['view'] = dict(view)
        out.update(recovery_attempted=False, observed_reads=False, use=None)
        return out

    try:
        identity = lifecycle_target.resolve(root, agent, generation, completed=completed,
                                            use_binding=not bool(generation))
        generation = identity['gen']
    except Exception as error:
        return result('unavailable', reason=str(error))
    path = _delivery_path(root, agent, generation)
    shown = path.relative_to(root).as_posix()
    if not path.is_file():
        return result('absent', reason=f'no delivery record at {shown}')
    try:
        record = json.loads(path.read_text())
        if not isinstance(record, dict):
            raise ValueError('the record is not a JSON object')
    except (OSError, ValueError) as error:
        return result('unavailable', reason=f'the delivery record {shown} cannot be read: {error}')
    if isinstance(record.get('view'), dict):
        view.update(status=record['view'].get('status'),
                    degraded_sections=list(record['view'].get('degraded_sections') or []))
        # Where the view is, when it was built and from which packet: the readers of those record
        # fields (A209's pre-gate review 11), so the printed line says which view it describes.
        for key, value in (('path', record['view'].get('path')), ('operation', record['view'].get('operation')),
                           ('built_at', record.get('built_at')),
                           ('packet_request_id', record.get('packet_request_id'))):
            if value:
                view[key] = value
    request_id = record.get('request_id')
    # A record for another Studio root names paths in that root: nothing below compares.
    if record.get('root') != str(root):
        return result('stale', moved=['root'], request_id=request_id)
    moved = [key for key, want in (('agent', agent), ('generation', generation)) if record.get(key) != want]
    revisions = record.get('source_revisions')
    if not isinstance(revisions, dict) or not revisions:
        return result('unavailable', request_id=request_id,
                      reason=f'the delivery record {shown} names no source revisions, so it cannot be compared')
    try:
        projection = vp.ViewerProjection.from_repo_root(root)
        authority = projection.authority_revision()
        inventory = capture_inventory(root, agent, principal_for(root, agent), projection=projection)
    except index_surfaces.IndexLockTimeout:
        # Its own named cause, with the lock and its holder, in words that are not a timeout
        # of the delivery (AC1: the line never reads a timeout; sa.skeptic 219, note 5).
        return result('unavailable', request_id=request_id, cause='index-lock-held',
                      reason=f'the index lock {index_surfaces.INDEX_LOCK_RELATIVE_PATH.as_posix()} is held '
                             f'by {_lock_holder(root)}, so the inventory could not be captured to compare')
    except Exception as error:
        return result('unavailable', request_id=request_id,
                      reason=f'the inventory capture could not run: {type(error).__name__}: {error}')
    current = dict(inventory_identity=_hash(_json({k: inventory.get(k) for k in (
                       'scope', 'roots', 'declared_uids', 'principal', 'authority_revision', 'sources')}).encode()),
                   authority_revision=authority)
    moved += [key for key in _MATCHED_FIELDS if current[key] != record.get(key)]
    for source_path, digest in sorted(revisions.items()):
        try:
            if digest == ABSENT_WITNESS:        # a source the view found absent: it must still be absent
                unchanged = not Path(source_path).exists()
            elif digest == UNREADABLE_WITNESS:  # one whose bytes could not even be read: still unreadable
                try:
                    Path(source_path).read_bytes()
                    unchanged = False
                except OSError:
                    unchanged = True
            else:
                unchanged = _hash(Path(source_path).read_bytes()) == digest
        except OSError:
            unchanged = False  # a source that is gone has moved
        if not unchanged:
            moved.append(source_path)
    journal = record.get('run_journal')
    if isinstance(journal, dict):
        # The run journal is bound by the prefix the view read: a later append keeps it fresh, a shorter
        # file or a rewrite of the bytes the view read moves it.
        try:
            head = Path(journal['path']).read_bytes()[:int(journal['length'])]
            fresh = len(head) == int(journal['length']) and _hash(head) == journal['sha256']
        except (OSError, KeyError, TypeError, ValueError):
            fresh = False
        if not fresh:
            moved.append(str(journal.get('path')))
    if moved:
        if not set(moved) & {'agent', 'generation', 'authority_revision'}:
            # Only this agent's work or its sources moved: ordinary once it claims work during
            # its boot, so the line says it is information (contract item 1; sa.skeptic 219, 4).
            return result('stale', moved=moved, request_id=request_id, note=ORDINARY_STALE)
        return result('stale', moved=moved, request_id=request_id)
    return result('delivered', request_id=request_id)
