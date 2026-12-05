"""A1 current recall packet: complete visible index union, one ranker, exact sources.

Current packet selection consumes source-bound pruning without a provider call.
Usage, current boot and cache have separate consumer contracts. External reach
is an explicitly selected, separately labelled local-export surface.
Legacy/historical distiller APIs retain their defaults.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from lib import distiller, distiller_query as dq, governed_path, index_board_columns, index_surfaces, task_circle as tc
from lib import pruning_contract as pc, viewer_projection as vp
from lib.distiller_ranker import FEATURE_NAMES, CURRENT_FEATURE_NAMES, CURRENT_PROFILE_ID, SqliteRankIndex, RankingContext, current_profile_definition
from lib.distiller_edge import source_bound_chunks
from lib import orient_usage, orient_reach
from lib.normalized_body_hash import normalized_body_bytes_from_bytes
from lib.orient_stage_c import StudioBodyReader
from lib.original_access import for_viewer

PACKET_VERSION = 1
METADATA_FIELDS = ("title", "description", "tags", "type", "status", "state", "modified")
PENDING = ("live-relevance-and-repeated-use-acceptance",)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ContextPacket:
    """Evidence cannot be mutated through a consumer's dict; observations are separate."""
    evidence_json: str
    observations_json: str
    _chunk_snapshot: object = field(default=None, repr=False, compare=False)
    _read_context: object = field(default=None, repr=False, compare=False)

    @property
    def evidence(self):
        return json.loads(self.evidence_json)

    def as_dict(self):
        return {"packet_version": PACKET_VERSION, "evidence": self.evidence,
                "observations": json.loads(self.observations_json)}

    def page(self, offset=0, limit=100):
        if type(offset) is not int or offset < 0 or type(limit) is not int or limit < 1:
            raise ValueError("page offset must be nonnegative and limit positive")
        inventory = self.evidence["inventory"]
        end = min(offset + limit, len(inventory))
        return {"items": inventory[offset:end], "total": len(inventory),
                "next_offset": end if end < len(inventory) else None,
                "snapshot": self.evidence["snapshot"]["identity"]}


def _visible(projection, viewer, uids):
    result = projection.filter_visible_uids(tuple(uids), viewer)
    if not result.ok:
        raise ValueError("viewer projection unavailable") from result.error
    return tuple(result.value)


def visible_adapter(projection, viewer):
    """uids -> the subset this viewer may see, or None when the projection cannot answer
    (_visible's ValueError read as None): the shape the work page's ViewerContext.visible
    has and list_rows.rows_pointing_at takes. The ONE adapter both task-orient paths pass
    (dev-spec f0151830c105 item 9)."""
    def visible(uids):
        try:
            return set(_visible(projection, viewer, uids))
        except ValueError:
            return None
    return visible


def _records(connection, visible_uids):
    """Decode only admitted metadata from the shared index read transaction."""
    cursor = connection.execute("SELECT * FROM entries")
    names = [col[0] for col in cursor.description]
    records = {}
    for values in cursor:
        columns = dict(zip(names, values))
        if columns["uid"] not in visible_uids:
            continue
        try:
            fm = json.loads(columns.get("fm_json") or "{}")
        except (ValueError, TypeError):
            raise ValueError("index metadata malformed; run tropo-rebuild-index.py --apply")
        if not isinstance(fm, dict):
            raise ValueError("index metadata is not an object")
        record = dict(fm)
        # The release board's columns (lib/index_board_columns) are the board's, not metadata: a record is the same before and after they exist.
        record.update({key: value for key, value in columns.items()
                       if value is not None and key != "fm_json" and not index_board_columns.is_board_column(key)})
        records[str(record["uid"])] = record
    return records


def _unknown_pruning(uid, reason, *, exception=None):
    return {"uid": uid, "status": "unknown", "eligible": True,
            "body_rot_screened": False, "reason": reason, "exception": exception,
            "declared_verdict": None, "effective_verdict": None,
            "override_current": False, "findings": [], "contract_evaluated": False}


def _source_pruning(uid, source, current_records, origin_studio, *, exception=None):
    """Adapt one immutable reader capture to the existing pruning authority.

    No policy/evidence/override rules are duplicated here. The stricter current
    use boundary keeps stale locators and unresolved origin/policy eligible as
    unknown even when the validator can recover an old evidence occurrence.
    """
    decision = _unknown_pruning(uid, "PRUNING_SOURCE_KIND_UNSUPPORTED", exception=exception)
    decision["source_revision_sha256"] = source.revision_sha256
    if source.source_kind != "governed-body" or source.source_bytes is None:
        return decision
    snapshot = pc.parse_markdown_bytes(source.source_bytes, source.citation_path)
    if source.body != snapshot.body or pc.source_scalar(snapshot.frontmatter_text, "uid") != uid:
        return _unknown_pruning(uid, "PRUNING_SOURCE_IDENTITY", exception=exception)
    if snapshot.frontmatter.get("type") in {"agent", "principal", "identity", "charter", "transfer"}:
        exception = exception or "required-identity-charter-transfer"
    decision["exception"] = exception
    decision["body_sha256"] = hashlib.sha256(source.body).hexdigest()
    decision["normalized_body_sha256"] = hashlib.sha256(
        normalized_body_bytes_from_bytes(source.source_bytes)).hexdigest()
    if "pruning" not in snapshot.frontmatter:
        decision.update(status="unjudged", reason="PRUNING_ABSENT")
        return decision
    block = snapshot.frontmatter["pruning"]
    result = pc.evaluate_pruning_contract(
        uid=uid, path=source.citation_path, block=block, body=source.body,
        current_t1=decision["body_sha256"], current_t2=decision["normalized_body_sha256"],
        current_records=current_records)
    local_origin = isinstance(block, dict) and origin_studio is not None and block.get("origin_studio") == origin_studio
    codes = [finding.code for finding in result.findings]
    if not local_origin:
        codes.append("PRUNING_ORIGIN_POLICY_UNRESOLVED")
    valid = bool(local_origin and result.applicable and result.has_pruning
                 and result.t1_current and result.t2_current and result.policy_current
                 and result.severity == "PASS" and result.effective_verdict is not None)
    decision.update(contract_evaluated=True, status="valid" if valid else "unknown",
                    body_rot_screened=valid, declared_verdict=result.declared_verdict,
                    effective_verdict=result.effective_verdict if valid else None,
                    override_current=result.override_current, findings=codes,
                    t1_current=result.t1_current, t2_current=result.t2_current,
                    policy_current=result.policy_current, origin_resolved=local_origin)
    if not valid:
        decision["reason"] = ",".join(codes) or "PRUNING_UNRESOLVED"
        if local_origin and result.override_current:
            # The canonical evaluator lets a valid human keep survive policy
            # drift. Preserve it without certifying the stale screening.
            decision["effective_verdict"] = "keep"
            decision["reason"] = "keep-override;" + decision["reason"]
    elif result.effective_verdict == "keep":
        decision["reason"] = "keep-override"
    elif exception:
        decision["reason"] = exception
    else:
        decision.update(eligible=False, reason="pruning:" + result.effective_verdict)
    return decision


#: What `evidence.activity` holds on the boot path, stated in the packet beside it.
BOOT_ACTIVITY_SCOPE_MEANING = (
    "events that reference this agent's owned or assigned work (roots and assigned roots), or are "
    "addressed to its principal or agent root, plus the replies correlated to them; every visible "
    "event is still read to join replies and to classify a request as answered or unanswered")


def _event_activity(root, viewer, projection, scope_uids, records, anchor=None, activity_scope=None):
    try:
        spec = importlib.util.spec_from_file_location(
            "orient_event_reader", Path(__file__).resolve().parents[1] / "tropo-check-events.py")
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        party = viewer.principal_uid
        named = None  # the refs a row may name: the selection scope, as before C4
        if activity_scope is None:
            roots = {record.get("agent_root_uid") for record in records.values()
                     if record.get("party_uid") == party or record.get("uid") == party}
            agent_roots = tuple(uid for uid in roots if uid)
        else:
            # A row keeps naming every visible record it references, as it did when the
            # scope was every inventory uid; only the SELECTION narrows (sa.skeptic 219,
            # finding 1: a request addressed to the agent about a record outside its work
            # lost that ref, and a view-side projection had hidden the loss from AC2's oracle).
            # The work joins it: an assigned root with no inventory row is still work, and the
            # view keeps an event in the window by the work its refs name.
            named = tuple(sorted(set(scope_uids) | set(activity_scope["work"])))
            # C4 f01591b39b87 contract item 3: the boot narrows read_context_activity's
            # INPUTS, never its events. `work` is roots plus assigned roots; `addressed`
            # is the one definition the boot view already uses (_addressed_uids), carried
            # in here, so the packet stops deriving agent roots a second way from index
            # records. The reader still loads and reads EVERY visible event to join
            # replies and classify request_state: a predicate before selection would
            # drop a third party's reply and boot an answered request as unanswered.
            scope_uids = tuple(sorted(activity_scope["work"]))
            agent_roots = tuple(sorted(uid for uid in activity_scope["addressed"] if uid != party))
        result = reader.read_context_activity(root, viewer=viewer, projection=projection,
            scope_uids=scope_uids, party_uid=party, agent_root_uids=agent_roots,
            anchor_uid=anchor, anchor_record=records.get(anchor) if anchor else None, ref_uids=named)
        if activity_scope is not None:
            result["scope"] = "boot"
            result["scope_meaning"] = BOOT_ACTIVITY_SCOPE_MEANING
        return result
    except Exception as error:
        result = {"status": "unavailable", "events": [], "count": None,
                  "reason": type(error).__name__, "cursor_mutated": False}
        if activity_scope is not None:
            result["scope"] = "boot"
        if anchor:
            # An unreadable bus must not look like a quiet one (f0152aba5a10 AC4).
            from lib import work_activity
            result["about_work"] = work_activity.classify(
                root, work_uid=anchor, record=None, events=(),
                load_error=f"{type(error).__name__}: {error}")
        return result


_READ_CONTEXT_ISSUER = object()


@dataclass(frozen=True)
class PacketReadContext:
    """In-process source capture; never serialized or accepted from a caller."""
    evidence_sha256: str
    root: Path
    viewer: object
    projection: object
    deterministic: object
    reader: object
    records: dict
    captures: dict
    pointer_hashes: dict
    issuer: object = field(repr=False)


def current_read_context(packet):
    context = packet._read_context
    if type(context) is not PacketReadContext or context.issuer is not _READ_CONTEXT_ISSUER:
        raise ValueError('packet paid read requires an issued in-process source context')
    if hashlib.sha256(packet.evidence_json.encode()).hexdigest() != context.evidence_sha256:
        raise ValueError('packet evidence changed after source capture')
    return context


def validate_read_context(packet):
    """Current visibility and exact captured source/pointer bytes before approval."""
    context = current_read_context(packet)
    projection = orient_usage._fresh_projection(context.projection)
    current = vp.ViewerProjection.from_repo_root(context.root)
    if context.projection._resolver is None or current._resolver is None or (
            current._resolver.revision != context.projection._resolver.revision):
        raise ValueError('paid source authority changed; request a fresh preview')
    visible = projection.filter_visible_uids(tuple(context.captures), context.viewer)
    if not visible.ok or set(visible.value) != set(context.captures):
        raise ValueError('paid source visibility changed; request a fresh preview')
    for path, expected in context.pointer_hashes.items():
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
            raise ValueError('paid source or pruning declaration changed; request a fresh preview')
    for source in context.captures.values():
        if hashlib.sha256(Path(source.citation_path).read_bytes()).hexdigest() != source.revision_sha256:
            raise ValueError('paid source changed; request a fresh preview')
    return context


def ranking_timestamp(value):
    """Parse an explicit declaration for the pure ranker; never read a clock."""
    result = {"declared_value":value if isinstance(value,str) else None,
              "declared_type":type(value).__name__, "epoch_seconds":None, "normalized_utc":None}
    if not isinstance(value,str) or not value.strip():
        return result
    try:
        text=value.strip();parsed=dt.datetime.fromisoformat(text.replace('Z','+00:00'))
        if parsed.tzinfo is None:
            if len(text)!=10:return result
            parsed=parsed.replace(tzinfo=dt.timezone.utc)  # date-only source declarations
        parsed=parsed.astimezone(dt.timezone.utc)
        result.update(epoch_seconds=parsed.timestamp(),normalized_utc=parsed.isoformat())
    except (ValueError,OverflowError,OSError):
        pass
    return result


def _lexical_evidence(root, records, query, intent_terms, broad_terms, body_hits, reader, withheld=frozenset()):
    """Visible-only field evidence and request-local imported bodies before K.

    Canonical FTS stays unchanged. Standalone import wrappers are not content;
    their existing source reader supplies verified current cache/text instead.
    """
    allowed = frozenset(records) - withheld
    status = "complete"
    try:
        body_terms = {term:set(uids) for term,uids in query.visible_body_term_hits(intent_terms, allowed).items()}
    except dq.QueryError:
        body_terms = {term:set() for term in intent_terms}
        status = "partial"
    standalone = {uid for uid,record in records.items()
                  if record.get('type') == 'external-artifact' and not record.get('mount_uid')}
    body_hits.difference_update(withheld)
    for hits in body_terms.values():
        hits.difference_update(withheld)
    body_hits.difference_update(standalone)
    for hits in body_terms.values():hits.difference_update(standalone)
    sources, observations = {}, []
    for uid in sorted(standalone - withheld):
        try:
            if not records[uid].get('source_path'):
                raise ValueError('IMPORTED_SOURCE_UNRESOLVED')
            source = reader.source(uid)
            if source.source_kind not in {'extracted-cache','imported-text'}:
                raise ValueError('IMPORTED_BODY_UNSUPPORTED')
            if len(source.body) > 4 * 1024 * 1024:
                raise ValueError('IMPORTED_BODY_OVER_BOUND')
            tokens = set(dq.normalize_query_terms(source.body.decode('utf-8')))
            sources[uid] = source
            if tokens.intersection(broad_terms):body_hits.add(uid)
            for term in intent_terms:
                if term in tokens:body_terms[term].add(uid)
            observations.append({'uid':uid,'status':'available','source_kind':source.source_kind,
                'source_revision_sha256':source.revision_sha256,'body_sha256':hashlib.sha256(source.body).hexdigest()})
        except (OSError,ValueError) as error:
            status = 'partial'
            observations.append({'uid':uid,'status':'unavailable','reason':getattr(error,'code',str(error))})
    def text(value):
        if isinstance(value,str):return value
        if isinstance(value,(list,tuple)):return ' '.join(text(item) for item in value)
        return ''
    field_matches = {}
    frequencies = {term:0 for term in intent_terms}
    intent_set = set(intent_terms)
    for uid,record in records.items():
        fields = {name:sorted(intent_set.intersection(dq.normalize_query_terms(text(record.get(name)))))
                  for name in ('title','tags','description')}
        fields['body'] = [term for term in intent_terms if uid in body_terms[term]]
        for term in set().union(*(set(found) for found in fields.values())):frequencies[term] += 1
        field_matches[uid] = fields
    return field_matches, frequencies, sources, {'status':status,'sources':observations}


def assemble_packet(studio_root, *, task_uid=None, question=None, principal,
                    terms=(), include_uids=(), exclude_uids=(), history=False,
                    k=8, body_budget=400_000, ranking_time=None, projection=None,
                    viewer=None, body_reader=None, reach_source=None, reach_corpus=None, capture_read_context=False,
                    explicit_task_context=None, activity_scope=None):
    """Read-only current packet. K never enters discovery or circle membership.

    The inventory is complete relative to available index channels, not a claim
    of a complete/up-to-date Studio. Missing channels stay partial and available
    recall survives an unresolved anchor. All identifiers cross the same viewer
    projection before counts, matching, ranking, source reads or output.

    `activity_scope` (C4 f01591b39b87): None keeps today's activity exactly. The boot
    passes `{"work": ..., "addressed": ...}`, which become read_context_activity's
    inputs in place of every inventory uid; the loaded event union is never filtered.
    """
    if type(k) is not int or k < 0 or type(body_budget) is not int or body_budget < 0:
        raise ValueError("k and body_budget must be nonnegative integers")
    if ranking_time is not None:
        dt.datetime.fromisoformat(ranking_time.replace("Z", "+00:00"))
    started = time.monotonic()
    root = Path(studio_root).resolve()
    index_path = root / "vault/00-index.sqlite"
    if not index_path.is_file():
        raise ValueError("composed index unavailable; run python3 vault/tools/tropo-rebuild-index.py --apply")
    viewer = viewer or vp.Viewer(principal_uid=principal)
    own_projection = projection is None
    projection = projection or vp.ViewerProjection.from_repo_root(root)
    with sqlite3.connect(f"file:{index_path}?mode=ro", uri=True) as conn:
        conn.execute("BEGIN")
        if own_projection and isinstance(projection._graph, vp.SqliteGraphSource):
            # The existing projection and all three index readers share this
            # read transaction; no channel silently observes a later index.
            projection._graph._conn = conn
        # Authority resolves visibility first. Its own failures still refuse;
        # a supplied authoritative projection need not decode denied metadata.
        candidates = tuple(row[0] for row in conn.execute("SELECT uid FROM entries"))
        visible_ids = _visible(projection, viewer, candidates)
        records = _records(conn, frozenset(visible_ids))
        admitted_includes = _visible(projection, viewer, include_uids)
        admitted_excludes = _visible(projection, viewer, exclude_uids)
        anchor = task_uid if task_uid in records else None
        explicit_task = bool(anchor and not question) if explicit_task_context is None else bool(explicit_task_context and anchor)
        original_access = for_viewer(root, projection, viewer)
        withheld_originals = frozenset(uid for uid, row in records.items() if original_access.withheld(uid, row))
        reader = body_reader or StudioBodyReader(root, root / "vault/files", records, original_access=original_access)
        disclosure_reader = reader if isinstance(reader, StudioBodyReader) and reader.source_disclosure is not None else \
            StudioBodyReader(root, root / "vault/files", records, original_access=original_access)
        # Lexical intent is the user's question, not an automatically inferred anchor's title.
        intent_text = ' '.join(str(term) for term in terms)
        if question:
            intent_text += ' ' + question
        elif anchor:
            intent_text += ' ' + str(records[anchor].get('title') or '') + ' ' + ' '.join(str(tag) for tag in (records[anchor].get('tags') or ()))
        intent_terms = dq.content_query_terms(intent_text)
        # No fabricated anchor for prose or unavailable/denied task requests.
        term_text = " ".join(str(t) for t in terms)
        if question:
            term_text += " " + question
        if anchor:
            term_text += " " + " ".join(str(records[anchor].get(f) or "")
                                        for f in ("title", "tags"))
        query_terms = dq.normalize_query_terms(term_text)
        safe_metadata = {uid: {field: rec.get(field) for field in METADATA_FIELDS}
                         for uid, rec in records.items()}
        index_identity = _digest(safe_metadata)
        query = dq.SqliteQueryIndex(index_path, index_as_of=index_identity)
        query._conn = conn
        diagnostics = []
        try:
            body_hits = set(_visible(projection, viewer, query.search_body_uids(query_terms)))
            fts_status = "complete"
        except dq.QueryError:
            body_hits = set()
            fts_status = "unavailable"
            diagnostics.append("body FTS unavailable; rebuild the composed index")
        metadata_hits = set(dq.InMemoryQueryIndex(
            {uid: " ".join(str(rec.get(f) or "") for f in METADATA_FIELDS)
             for uid, rec in records.items()}, index_as_of=index_identity).search_uids(query_terms))
        field_matches, document_frequencies, lexical_sources, lexical_body_evidence = _lexical_evidence(
            root, records, query, intent_terms, query_terms, body_hits, reader, withheld_originals)
        # Metadata has already crossed total projection; body hits do so above.
        matches = metadata_hits | body_hits | set(admitted_includes)
        seeds = dq.PrevalidatedQuerySeeds(viewer, index_identity, tuple(sorted(matches)), True)
        circle_index = tc.SqliteStructuralIndex(index_path, index_as_of=index_identity)
        circle_index._conn = conn
        rank_index = SqliteRankIndex(index_path)
        rank_index._conn = conn
        ranking_context = RankingContext(viewer, ranking_time,
            {uid:ranking_timestamp(record.get("modified")) for uid,record in records.items()},
            {uid:{"term_matches":field_matches[uid],
                  "named_query":dq.named_query_evidence(question, records[uid]),
                  "explicit":uid in admitted_includes or (uid == anchor and explicit_task)} for uid in visible_ids},
            index_identity, reference_timestamp=ranking_timestamp(ranking_time), query_terms=intent_terms,
            document_frequencies=document_frequencies, visible_document_count=len(records),
            explicit_task_context=explicit_task)
        result = distiller.orient_deterministic(
            anchor or "", viewer, 0, projection=projection,
            circle_index=circle_index, rank_index=rank_index, query_seeds=seeds,
            complete_recall=True, ranking_context=ranking_context)
        if not result.ok:
            raise ValueError("current recall/ranking unavailable") from result.error
        orientation = result.value
        # Imported sources inspected before K must still name the captured bytes.
        for source in lexical_sources.values():
            if hashlib.sha256(Path(source.citation_path).read_bytes()).hexdigest() != source.revision_sha256:
                raise ValueError('imported lexical source changed during ranking; retry from current source')
        inventory = []
        declined_sources = set()
        for rank, item in enumerate(orientation.items, 1):
            uid, rec = item.uid, records[item.uid]
            try:
                home = reader.source_path(uid)
                if disclosure_reader.source_declined(uid):
                    declined_sources.add(uid)
                    home = None
            except (ValueError, governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath):
                home = None
            locator = str(home) if home is not None else None
            channels = []
            if item.circle_member.relation != tc.REL_QUERY_SEED:
                channels.append("graph")
            if uid in metadata_hits:
                channels.append("metadata")
            if uid in body_hits:
                channels.append("request-local-imported-body" if uid in lexical_sources else "body-fts")
            if uid in admitted_includes:
                channels.append("explicit-include")
            historical = index_surfaces.is_archive_record(rec)
            excluded = ("explicit-exclude" if uid in admitted_excludes else
                        "history-outside-current-scope" if historical and not history
                        and uid not in admitted_includes else None)
            inventory.append({"uid": uid, "title": rec.get("title") or uid,
                "type": rec.get("type") or "", "status": rec.get("status") or "",
                "rank": rank, "score": item.ranked_member.score,
                "contributions": item.ranked_member.contributions,
                "feature_values": item.ranked_member.breakdown.as_dict(),
                "feature_evidence": item.ranked_member.feature_evidence,
                "relation": item.circle_member.relation, "distance": item.circle_member.distance,
                "via": item.circle_member.via or None, "match_sources": channels,
                "match": "both" if "graph" in channels and (uid in metadata_hits or uid in body_hits)
                         else "graph" if "graph" in channels else ("source-body" if uid in lexical_sources else "fts") if uid in body_hits
                         else "metadata" if uid in metadata_hits else "explicit",
                "historical": historical, "current_authority": False if historical else None,
                "selection_exclusion": excluded, "locator": locator,
                "source_home_status": "withheld" if uid in declined_sources else "resolved" if locator else "unresolved"})
        # Rank first, then screen enough candidates to fill K. The remaining
        # inventory is explicitly unexamined, never implicitly screened.
        current_records = [record for record in records.values()
                           if not index_surfaces.is_archive_record(record)]
        try:
            origin_studio = pc.resolve_origin_studio(root)
        except pc.PruningContractError:
            origin_studio = None
        pruning_context = {"origin_studio": origin_studio,
            "authority_scope": "viewer-visible-current-index",
            "authority_sha256": _digest([
                {key: record.get(key) for key in ("uid", "type", "status", "state", "runner", "version", "principal_class")}
                for record in current_records if record.get("type") in {"loop", "principal"}])}
        decisions, captures, unavailable = {}, {}, {}
        required = [anchor] if anchor and anchor not in admitted_excludes else []

        def screen(uid):
            if uid in decisions:
                return decisions[uid]
            exception = ("task-context" if uid in required else
                         "explicit-history" if history or uid in admitted_includes else None)
            try:
                if uid in withheld_originals:
                    raise ValueError("ORIGINAL_WITHHELD")
                if uid in declined_sources:
                    raise ValueError("SOURCE_DECLINED")
                source = reader.source(uid)
                if not source.revision_sha256 or source.source_bytes is None:
                    raise ValueError("source revision unavailable")
                captures[uid] = source
                decision = _source_pruning(uid, source, current_records, origin_studio, exception=exception)
            except (OSError, ValueError, pc.PruningContractError) as error:
                reason = getattr(error, "code", None) or str(error)
                unavailable[uid] = reason
                decision = _unknown_pruning(uid, reason, exception=exception)
            decisions[uid] = decision
            return decision

        count = 0
        for row in inventory:
            if count >= k:
                break
            if row["selection_exclusion"] is not None:
                continue
            if screen(row["uid"])["eligible"]:
                count += 1
        for uid in required:
            screen(uid)

        # Revalidate EVERY inspected source, including those about to suppress
        # a slot. A source race cannot leave a stale exclusion in force. After
        # this check, text/hash/rendering use only the immutable captures.
        for uid, source in captures.items():
            try:
                unchanged = hashlib.sha256(Path(source.citation_path).read_bytes()).hexdigest() == source.revision_sha256
            except OSError:
                unchanged = False
            if not unchanged:
                unavailable[uid] = "source-changed"
                decisions[uid] = _unknown_pruning(uid, "source-changed", exception=decisions[uid]["exception"])
        for row in inventory:
            decision = decisions.get(row["uid"])
            if decision and not decision["eligible"] and row["selection_exclusion"] is None:
                row["selection_exclusion"] = decision["reason"]
            if (decision and decision["exception"] == "explicit-history"
                    and decision["effective_verdict"] in pc.VERDICTS):
                row["historical"], row["current_authority"] = True, False
        selected = [row["uid"] for row in inventory if row["selection_exclusion"] is None][:k]
        body_uids = list(dict.fromkeys(required + selected))
        blocks, source_states, chunk_omissions = [], [], []
        ranked_sources = {row['uid']: row for row in inventory}
        remaining = body_budget
        for uid in body_uids:
            try:
                if uid in unavailable:
                    raise ValueError(unavailable[uid])
                source = captures[uid]
                text = source.body.decode("utf-8")
                if len(text) > remaining:
                    source_states.append({"uid": uid, "status": "excluded", "reason": "body-budget"})
                    continue
                decision = decisions[uid]
                namespace, namespace_status = orient_usage.source_namespace(root, projection, uid)
                domain = "raw-post-frontmatter" if source.source_kind == "governed-body" else "extracted-text"
                chunks, omissions = source_bound_chunks(source_uid=uid, source_namespace=namespace,
                    revision_sha256=source.revision_sha256, domain=domain, body_bytes=source.body)
                chunk_omissions.extend(omissions)
                block = {"uid": uid, "delivery_tier": "governed", "source_kind": source.source_kind,
                    "imported_origin": source.source_kind != "governed-body",
                    "locator": source.citation_path, "revision_sha256": source.revision_sha256,
                    "body_sha256": hashlib.sha256(source.body).hexdigest(),
                    "normalized_body_sha256": decision.get("normalized_body_sha256"),
                    "source_namespace_status": namespace_status, "chunk_status": "source-bound",
                    "rank": ranked_sources[uid]['rank'],
                    "inclusion": {key: ranked_sources[uid][key] for key in ('relation', 'via', 'match_sources')},
                    "pruning": decision,
                    "role": "task-context" if uid == anchor else "ranked-selection"}
                for chunk in chunks:
                    blocks.append({**block, **chunk.as_dict(), "span": {
                        "start": chunk.char_start, "end": chunk.char_end,
                        "unit": "unicode-codepoint", "domain": domain}})
                remaining -= len(text)
                source_states.append({"uid": uid, "status": "captured", "revision_sha256": source.revision_sha256})
            except (OSError, ValueError) as error:
                source_states.append({"uid": uid, "status": "unavailable",
                                      "reason": getattr(error, "code", None) or str(error)})
        captured_uids = {block["uid"] for block in blocks}
        selected_screened = sum(uid in captured_uids and decisions[uid]["body_rot_screened"] for uid in body_uids)
        fully_screened = bool(body_uids) and selected_screened == len(body_uids)
        pruning = {"status": "complete" if fully_screened else "partial" if decisions else "not-executed",
            "body_rot_screened": fully_screened, "context": pruning_context,
            "examined_count": len(decisions), "unexamined_count": len(inventory) - len(decisions),
            "valid_count": sum(decision["body_rot_screened"] for decision in decisions.values()),
            "unknown_count": sum(not decision["body_rot_screened"] for decision in decisions.values()),
            "selected_count": len(body_uids), "selected_screened_count": selected_screened,
            "selected_unknown_count": len(body_uids) - selected_screened,
            "scope": "ranked prefix plus required task context; not whole-corpus screening",
            "decisions": [decisions[row["uid"]] for row in inventory if row["uid"] in decisions],
            "exclusions": [{"uid": row["uid"], "rank": row["rank"], "reason": row["selection_exclusion"]}
                           for row in inventory if row["selection_exclusion"] is not None]}
        activity = _event_activity(root, viewer, projection, tuple(row["uid"] for row in inventory), records,
                                   anchor=anchor, activity_scope=activity_scope)
        # f0151830c105 item 9: every working-list row that points at the anchor, scoped to
        # this viewer through the one adapter, with the uids this index holds, so a list
        # fetched without a rebuild is counted apart from a denied one. Null for an
        # unresolved anchor: a denied, an unindexed and a nonexistent --task read alike.
        from lib import list_rows
        rows_pointing = (list_rows.rows_pointing_at(root, anchor, visible=visible_adapter(projection, viewer),
                                                    indexed=candidates)
                         if anchor else None)
        external, external_blocks = orient_reach.retrieve_installed(root,
            source_id=reach_source, corpus_id=reach_corpus, principal=viewer.principal_uid,
            query=" ".join(query_terms), request_id=str(uuid.uuid4()))
        external_identity = {**external, 'results': [
            {key: value for key, value in result.items() if key not in ('request_id', 'retrieved_at')}
            for result in external['results']]}
        snapshot = {"index_kind": "composed-sqlite", "visible_metadata_sha256": index_identity,
                    "source_revisions": source_states, "index_source_freshness": "unverified",
                    "source_completeness": "unknown"}
        snapshot["identity"] = _digest({"metadata": index_identity, "inventory": inventory,
                                        "sources": source_states, "viewer": vars(viewer), "pruning": pruning,
                                        "activity": activity, "external": external_identity})
        evidence = {"schema_version": PACKET_VERSION, "anchor": {"uid": anchor,
                    "status": "resolved" if anchor else "unresolved-or-not-visible" if task_uid else "not-requested"},
            "query": question, "viewer": vars(viewer),
            "scope": {"terms": list(query_terms), "include_uids": list(admitted_includes),
                      "exclude_uids": list(admitted_excludes), "history": history},
            "snapshot": snapshot, "ranking": {"reference_time": ranking_time,
                      "profile": orientation.ranked.weights.as_dict(), "tilt": orientation.ranked.tilt,
                      "contribution_order": list(CURRENT_FEATURE_NAMES), "profile_id": CURRENT_PROFILE_ID,
                      "profile_definition": current_profile_definition(),
                      "lexical_context": {"query_terms":list(intent_terms), "explicit_task_context":explicit_task,
                          "visible_document_count":len(records), "document_frequencies":document_frequencies,
                          "body_evidence":lexical_body_evidence},
                      "recency": "declared-modified; unknown or future contributes zero",
                      "retrieval_match_contribution": "visible-IDF original-intent coverage plus title/tag evidence"},
            "recall": {"total": len(inventory), "complete": fts_status == "complete" and lexical_body_evidence['status'] == 'complete',
                       "relative_to": "available composed index; source completeness unknown",
                       "channels": {"graph": "complete", "metadata": "complete", "body-fts": fts_status,
                                    "request-local-imported-body":lexical_body_evidence['status']},
                       "resource_bound": None, "pageable": True},
            "inventory": inventory, "selected_uids": selected, "k": k,
            "body_budget": body_budget, "blocks": blocks, "body_states": source_states,
            "chunking": {"version": "orient-source-span/1", "count": len(blocks),
                         "complete": bool(body_uids) and not chunk_omissions
                         and all(state['status'] == 'captured' for state in source_states)
                         and len(captured_uids) == len(body_uids),
                         "relative_to": "selected sources plus required task context",
                         "omissions": chunk_omissions},
            "reference_observations": [{**vars(r), "provenance": r.provenance}
                                       for r in orientation.reference_observations],
            "activity": activity, "rows_pointing_at": rows_pointing,
            "external": external, "external_blocks": external_blocks,
            "pruning": pruning,
            "usage": {"status": "unobserved", "used": None},
            "diagnostics": diagnostics, "pending": list(PENDING)}
    observations = {"request_id": str(uuid.uuid4()), "invoked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "duration_seconds": time.monotonic() - started, "model_calls": 0,
                    "external_reach": {"status": external['status'], "candidate_count": external['candidate_count'],
                        "requests": [{key: result[key] for key in ('request_id', 'source_id', 'retrieved_at', 'status')}
                                     for result in external['results']]},
                    "packet_assembled": True, "delivery": "not-observed", "usage": None}
    evidence_json = _canonical(evidence)
    initial = ContextPacket(evidence_json, _canonical(observations),
                            orient_usage._issue_snapshot(root, evidence_json))
    mapping = orient_usage.resolve_chunk_mapping(initial, viewer=viewer, projection=projection)
    if (mapping.get("diagnostic") or {}).get("code") in {"ACCESS_DENIED", "VIEWER_MISMATCH", "SOURCE_STALE", "CHUNK_MISMATCH"}:
        raise ValueError("chunk snapshot became unavailable before delivery: " + mapping["diagnostic"]["code"])
    evidence["chunk_mapping"] = mapping
    evidence_json = _canonical(evidence)
    if not capture_read_context:
        return ContextPacket(evidence_json, _canonical(observations),
                             orient_usage._issue_snapshot(root, evidence_json))
    # Retain only the actual captured source objects for the explicit paid
    # consumer. No serialized packet can recreate this handle or its circle.
    import copy
    captured_records = copy.deepcopy(records)
    pointer_hashes = {}
    for uid, source in captures.items():
        pointer = reader.source_path(uid)
        raw = source.source_bytes if source.source_kind == 'governed-body' else pointer.read_bytes()
        pointer_hashes[str(pointer)] = hashlib.sha256(raw).hexdigest()
        if source.source_kind == 'governed-body' and pointer_hashes[str(pointer)] != source.revision_sha256:
            raise ValueError('source changed before paid context capture')
        captured_records[uid].update(pc.parse_markdown_bytes(raw).frontmatter)
    context = PacketReadContext(hashlib.sha256(evidence_json.encode()).hexdigest(), root, viewer,
        projection, orientation, reader, captured_records, dict(captures), pointer_hashes, _READ_CONTEXT_ISSUER)
    return ContextPacket(evidence_json, _canonical(observations),
                         orient_usage._issue_snapshot(root, evidence_json), context)


def compatibility_answer(packet):
    """Legacy required display fields projected from the single packet ranking."""
    ev = packet.evidence
    by_uid = {row["uid"]: row for row in ev["inventory"]}
    sources = {row["uid"]: row for row in ev["blocks"]}
    items = []
    for uid in ev["selected_uids"]:
        row = by_uid[uid]
        items.append({**row, "why": ", ".join(row["match_sources"]) + ": " + row["relation"],
                      "where": sources.get(uid, {}).get("locator") or row.get("locator") or "", "modified": "",
                      "stale": False, "indexed": True, "catalog_age_days": None})
    anchor = ev["anchor"]["uid"]
    return {"ok": True, "task": anchor or "", "task_title": ev["query"] or by_uid.get(anchor, {}).get("title", "Unresolved anchor"),
            "question": ev["query"], "anchor": ev["anchor"], "items": items, "k": ev["k"],
            "ranked_total": len(ev["inventory"]), "draw_budget": None,
            "one_hop": {}, "keyword_recall": {}, "reference_observations": ev["reference_observations"],
            "packet": packet.as_dict()}


def render_packet_feed(packet):
    """A source-bound feed; no rereads, false complete-source claim or inferred use."""
    ev = packet.evidence
    lines = ["# Orient context packet", "", "Evidence only; source completeness is unknown.",
             f"Pruning: {ev['pruning']['status']} for selected bodies; "
             f"body_rot_screened={ev['pruning']['body_rot_screened']}; "
             f"{ev['pruning'].get('unexamined_count', 'unknown')} inventory entries unexamined. "
             "Use has not been observed. Cite the original source locators.", "",
             "## Recall inventory", "", _canonical(ev["recall"])]
    for row in ev["inventory"]:
        label = f"{row['uid']} {row['title']}"
        if row.get("locator"):
            label = f"[{label}]({row['locator']})"
        lines.append(f"- {row['rank']}. {label} — {', '.join(row['match_sources'])}"
                     + (f"; excluded: {row['selection_exclusion']}" if row['selection_exclusion'] else ""))
    for block in ev["blocks"]:
        lines.extend(["", f"## [{block['uid']}]({block['locator']})", "",
                      f"{block['source_kind']} · revision {block['revision_sha256']}", "", block["text"]])
        if block.get("chunk_id"):
            context = block.get("context_window") or {}
            lines.extend([f"Chunk: {block['chunk_id']}",
                          "Preceding context: " + context.get("preceding", ""),
                          "Following context: " + context.get("following", "")])
    if ev.get('external', {}).get('selection'):
        lines.extend(["", "## Explicit external reach", "",
                      "Unranked local export evidence; live source ACL freshness unverified. "
                      "External bodies are not governed Vault records.",
                      "Status: " + ev['external']['status']])
        for block in ev.get('external_blocks', []):
            lines.extend(["", f"### [{block['external_document_id']}]({block['locator']})", "",
                          f"External chunk {block['chunk_id']} · revision {block['revision']}",
                          f"Export permission: {block['permission_context']}", "", block['text']])
    lines.extend(["", "## Body accounting", "", _canonical(ev["body_states"]),
                  "", "## Pruning accounting", "", _canonical(ev["pruning"])])
    return "\n".join(lines) + "\n"
