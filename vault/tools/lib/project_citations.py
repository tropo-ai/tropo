"""Project-owned references: sources are read, never made writable."""
from __future__ import annotations

import contextlib
import io
from pathlib import Path

from lib import governed_path, index_surfaces
from lib.project_inbox import _tool
from lib.pruning_contract import parse_markdown_bytes
from lib.viewer_projection import Viewer
from lib.work_graph import patch_context_text, require_editable_work_source, source_relations


def citation_reasons(record):
    """Latest authored reason for each explicit reference, in source order."""
    reasons = {}
    for relation in record.get("relationships") or []:
        if (isinstance(relation, dict) and relation.get("rel") in {"refs", "references"}
                and isinstance(relation.get("to"), str) and relation.get("why")):
            reasons[relation["to"]] = relation["why"]
    return reasons


def cite_record(root, project, source_uid, why, actor, slug, renderer, index):
    """Return (source_uid, changed); refuse before writes on any scope doubt.

    The caller holds the index writer lock through receipt and board rendering.
    Visibility of the actor alone cannot authorize disclosure in shared source.
    """
    root = Path(root).resolve()
    refusal = "citation is unavailable in this project context"
    if not isinstance(why, str) or not why.strip():
        raise ValueError("citation requires a nonempty reason")
    why = why.strip()
    if project == source_uid or project not in index or source_uid not in index:
        raise ValueError(refusal)
    try:
        allowed, projection = renderer.project_visibility(root, project, index)
        visible = projection.filter_visible_uids([project, source_uid], Viewer(actor))
    except Exception as exc:
        raise ValueError(refusal) from exc
    if not visible.ok or set(visible.value) != {project, source_uid} or source_uid not in allowed:
        raise ValueError(refusal)
    path = governed_path.resolve_governed_path(project, root)
    if not path:
        raise ValueError(refusal)
    raw = path.read_bytes()
    record = parse_markdown_bytes(raw).frontmatter
    if record != index[project] or record.get("uid") != project or record.get("type") != "project":
        raise ValueError(refusal)
    require_editable_work_source(record, path, root)
    if source_relations(record, source_revision="project-citation").diagnostics:
        raise ValueError("project relationships need correction before citing")
    relations = record.get("relationships") or []
    if not isinstance(relations, list):
        raise ValueError("project relationships need correction before citing")
    updated = raw
    if citation_reasons(record).get(source_uid) != why:
        after = dict(record, relationships=[*relations, {"rel": "refs", "to": source_uid, "why": why}])
        updated = patch_context_text(raw.decode("utf-8"), record, after).encode("utf-8")
    indexed = next((row for row in index_surfaces.read_jsonl_strict(root / "vault/00-index.jsonl")
                    if row.get("uid") == project), {})
    pending = citation_reasons(indexed).get(source_uid) != why
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = _tool("tropo-rebuild-index").freshen_many(
                [project], root, source_replacements={path: updated} if updated != raw else None)
    except Exception as exc:
        # Exceptions may contain source metadata; never echo it into a receipt.
        raise ValueError("citation index refresh pending; retry the same request") from exc
    if code:
        raise ValueError("citation index refresh pending; retry the same request")
    return source_uid, updated != raw or pending
