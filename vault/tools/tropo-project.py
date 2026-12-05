#!/usr/bin/env python3
"""
---
uid: f01538d027bd
name: tropo-project
title: "tropo-project — project homes, files and boards"
type: tool
status: active
owner: talos
domain: "Create project homes, bring files with scoped consent, and work their boards and revisions."
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-project.py
script_path: vault/tools/tropo-project.py
spawnable_by:
  - all-executives
input:
  type: object
  description: "Use --help for the existing command arguments."
created: 2026-12-04
created_by: metis-g159
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: ship
trigger_description: "Create a project, bring named files, preview and confirm inferred files, or return to its board."
belt: true
belt_moment: create and change records
belt_invocation: python3 vault/tools/tropo-project.py --help
belt_hint: "Use new or bring with --named; use --inferred then --confirm for found files. Follow vault/playbooks/57a87001.md."
---
Render a project's local board, link a governed record/source into it, bring a person's files into it, or mark and
verify a milestone of one of its files.

Bringing files: named means only a file name or path the person literally gave, or a file they selected. Anything
resolved from a description, anything found, and every folder is inferred: preview it and move it only on their yes."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import governed_path, index_surfaces
from lib.project_inbox import _tool, _project_home
from lib.pruning_contract import parse_markdown_bytes
from lib.work_graph import patch_context_text, source_relations, plan_work_context, require_editable_work_source
from lib.viewer_projection import Viewer


def resolve_project(root, token, renderer, index):
    if token in index and index[token].get("type") == "project":
        return token
    matches = []
    for uid, item in index.items():
        if item.get("type") != "project":
            continue
        home = item.get("original_path") or ""
        if token in {home, Path(home).name, str(item.get("title", ""))}:
            matches.append(uid)
    if len(matches) != 1:
        raise ValueError("project must name one governed project UID, folder or title")
    return matches[0]


def actor_identity(root, requested, index):
    # Principal aliases and the sole-human default are the ordinary resolver.
    # A bound project agent is also an established actor in activation intake.
    if requested:
        for path in (root / "vault/agents").glob("*.md"):
            snapshot = parse_markdown_bytes(path.read_bytes())
            row = governed_path.identifiers_as_text(dict(snapshot.frontmatter), snapshot.frontmatter_text)
            if requested in {row.get("uid"), row.get("agent")}:
                return str(row["uid"]), str(row.get("agent") or row["uid"])
    return _tool("tropo-roadmap").resolve_actor(root, requested)


def require_writable(root, record, actor, slug, index, *, sidecar=None, home=None):
    """The shared work-source rule, or imported sidecar's bound writable home."""
    if sidecar is None:
        path = governed_path.resolve_governed_path(record.get("uid"), root)
        require_editable_work_source(record, path, root, home=home)
        return
    if record.get("mount_uid") or record.get("source_mount_uid") or record.get("state") == "archived" or record.get("status") == "locked":
        raise ValueError("record is not a writable local active source")
    work_home = _project_home(root, slug)
    if work_home:
        from lib.pair_move import inside
        if sidecar is not None and inside(sidecar, [work_home]):
            path = governed_path.resolve_governed_path(record['uid'], root)
            require_editable_work_source(record, path, root, imported=True, home=home)
            return
    raise ValueError("canonical sidecar is outside actor's bound writable project home")


def patched_membership(raw, project, why):
    before = parse_markdown_bytes(raw).frontmatter
    if source_relations(before, source_revision="project-link").diagnostics:
        raise ValueError("record relationships are malformed; nothing changed")
    parents = before.get("member_of") or []
    parents = [parents] if isinstance(parents, str) else parents
    relations = before.get("relationships") or []
    if not isinstance(parents, list) or not isinstance(relations, list):
        raise ValueError("record membership or relationships is malformed")
    after = dict(before, member_of=list(dict.fromkeys([*parents, project])))
    reasons = [r['why'] for r in relations if isinstance(r, dict) and r.get('rel') == 'member_of'
               and r.get('to') == project and r.get('why')]
    # Keep authored relation history; the last note is the current reason.
    if not reasons or reasons[-1] != why:
        after["relationships"] = [*relations, {"rel": "member_of", "to": project, "why": why}]
    return patch_context_text(raw.decode("utf-8"), before, after).encode("utf-8")


def _freshen(root, uid, replacements=None, create=False):
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = _tool("tropo-rebuild-index").freshen_many(
                [uid], root, source_replacements=replacements,
                require_absent_sources=tuple(replacements) if create else None)
    except Exception as exc:
        raise ValueError(f"index refresh pending: {exc}") from exc
    if code:
        raise ValueError("index refresh pending: " + output.getvalue().strip())


def link_record(root, uid, project, why, actor, slug, renderer, index):
    record = index.get(uid)
    if not record:
        raise ValueError("record or project is unavailable to this actor")
    _, projection = renderer.project_visibility(root, project, index)
    visible = projection.filter_visible_uids([uid, project], Viewer(actor))
    if not visible.ok or set(visible.value) != {uid, project}:
        raise ValueError("record or project is unavailable to this actor")
    plan_work_context(record, home_uid=project, inbox_uids=(), dependencies=(),
                      resolve=index.get, producer_uid=actor)
    path = governed_path.resolve_governed_path(uid, root)
    if not path or path.is_symlink() or path.parent.resolve() != root / "vault/files":
        raise ValueError("record is not a writable local source")
    raw = path.read_bytes()
    indexed = next((row for row in index_surfaces.read_jsonl_strict(root / "vault/00-index.jsonl")
                    if row.get("uid") == uid), {})
    edge_pending = project not in (indexed.get("member_of") or [])
    sidecar = None
    if record.get("type") == "external-artifact":
        pointer = record.get("source_sidecar")
        if not isinstance(pointer, str) or not pointer:
            raise ValueError("imported record has no canonical sidecar")
        sidecar = root / pointer
        if (not sidecar.is_relative_to(root) or sidecar.resolve() != sidecar or not sidecar.is_file()):
            raise ValueError("canonical sidecar is not a safe local file")
        metadata = parse_markdown_bytes(sidecar.read_bytes()).frontmatter
        if metadata.get("uid") != uid or metadata.get("original_path") != record.get("original_path"):
            raise ValueError("canonical sidecar and record disagree")
        source = root / str(record.get("original_path") or "")
        if source.resolve() != source or not source.is_relative_to(root):
            raise ValueError("original source is not a safe local path")
        if (sidecar.parent != source.parent / ".tropo-studio"
                or sidecar.name != source.name + ".tropo.md"):
            raise ValueError("canonical sidecar does not bind the original")
    require_writable(root, record, actor, slug, index, sidecar=sidecar, home=index[project])
    updated = patched_membership(raw, project, why)
    changed = raw != updated
    if sidecar is None:
        _freshen(root, uid, {path: updated} if changed else None)
    else:
        # Use the import pair's ordered stage/place/rollback primitives. This
        # keeps every unrelated byte; the authoritative sidecar lands first.
        from lib import import_pair
        prior = sidecar.read_bytes()
        companion = patched_membership(prior, project, why)
        changed = changed or prior != companion
        if changed:
            staged = []
            try:
                staged.append(import_pair._stage(sidecar, companion))
                staged.append(import_pair._stage(path, updated))
                import_pair._place(staged[0], sidecar)
                try:
                    import_pair._place(staged[1], path)
                except BaseException as failure:
                    import_pair._roll_back(sidecar, prior, failure)
                    raise
            finally:
                import_pair._discard(staged)
        # A retry repairs a stale edge even if the durable pair is unchanged.
        _freshen(root, uid)
    return uid, changed or edge_pending


def link_url(root, address, title, project, why, actor, slug, renderer, index):
    parsed = urlsplit(address)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or any(ord(c) < 32 for c in address):
        raise ValueError("source address must be an http or https URL")
    if not title or not title.strip():
        raise ValueError("a web source requires --title")
    require_writable(root, index[project], actor, slug, index)
    _, projection = renderer.project_visibility(root, project, index)
    visible = projection.filter_visible_uids(index, Viewer(actor))
    if not visible.ok:
        raise ValueError("record or project is unavailable to this actor")
    for uid, row in index.items():
        if uid in visible.value and row.get("source_url") == address and project in (row.get("member_of") or []):
            return link_record(root, uid, project, why, actor, slug, renderer, index)
    prepared = _tool("tropo-mint-id").prepare_birth(
        "document", author=slug, title=title, studio_root=root)
    header = parse_markdown_bytes(prepared.text.encode()).frontmatter
    header.update(owner=actor, description=title[:120], source_url=address,
                  availability="unchecked", member_of=[project],
                  extraction_scope=index[project].get("extraction_scope") or "private",
                  relationships=[{"rel": "member_of", "to": project, "why": why}])
    content = "---\n" + yaml.safe_dump(header, sort_keys=False, allow_unicode=True) + "---\n\n# " + renderer._label(title) + "\n\nSource: " + renderer._label(address) + "\n\nNot checked from here.\n"
    _freshen(root, prepared.uid, {prepared.path: content.encode()}, create=True)
    return prepared.uid, True


def new_then_bring(root, args, renderer):
    """`new "<name>" --named/--inferred`: create the project, then bring, the same gesture as `bring` after `new`.
    When `new` finds a match instead of creating, nothing is brought and the receipt says so."""
    from lib import project_bring
    from lib.project_creation import new_project
    try:
        with index_surfaces.index_write_lock(root):
            index = renderer.source_index(root)
            actor, slug = actor_identity(root, args.actor, index)
            result = new_project(root, args.title, args.member_of, args.slug, args.distinct, actor, slug,
                                 renderer, index)
        # The lock is released: bring syncs a shared checkout before it takes the lock again (AC11).
        if result.get("project") and result.get("home") and result["project"] not in index:
            try:
                result["bring"] = project_bring.run_bring(root, result["project"], args.actor,
                                                          named_paths=args.named, inferred=args.inferred,
                                                          resolve_project=resolve_project, renderer=renderer)
                code = project_bring.exit_code(result["bring"])
            except Exception as exc:  # new's receipt is printed whatever the bring did (B2)
                result["bring"] = dict(project=result["project"], home=result["home"], lines=[],
                                       refused=f"the bring stopped ({exc}); the project was created")
                code = 1
        else:
            found = result.get("project") or ", ".join(m["project"] for m in result.get("matches", []))
            result["bring"] = (f"nothing brought: new found {found} instead of creating a project. Bring the files "
                               "into the right one with: python3 vault/tools/tropo-project.py bring <project-uid> "
                               "--named <file>, or --inferred <path> to preview")
            code = 0
    except Exception as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('---', 2)[-1].strip())
    parser.add_argument("--studio", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--as", dest="actor")
    sub = parser.add_subparsers(dest="verb", required=True)
    board = sub.add_parser("board")
    board.add_argument("project")
    from lib.project_bring import NAMED_MEANS
    new = sub.add_parser("new", description=NAMED_MEANS)
    new.add_argument("title")
    new.add_argument("--member-of")
    new.add_argument("--slug")
    new.add_argument("--distinct", action="store_true")
    new.add_argument("--named", action="append", default=[],
                     help="then move this file in, unasked: only a name or path the person literally gave, or a file "
                          "they selected")
    new.add_argument("--inferred", action="append", default=[],
                     help="then preview, moving nothing: a file you found or resolved from a description, and every "
                          "folder")
    adopt = sub.add_parser("adopt")
    adopt.add_argument("project")
    adopt.add_argument("--slug")
    cite = sub.add_parser("cite")
    cite.add_argument("project")
    cite.add_argument("uid")
    cite.add_argument("--why", required=True)
    link = sub.add_parser("link")
    link.add_argument("project")
    link.add_argument("uid", nargs="?")
    link.add_argument("--url")
    link.add_argument("--title")
    link.add_argument("--why", required=True)
    milestone = sub.add_parser("milestone")
    milestone.add_argument("uid")
    milestone.add_argument("--name", required=True)
    milestone.add_argument("--abandon", action="store_true",
                           help="give up an interrupted mark of this name: close its journal line and remove its "
                                "staging files, touching nothing else")
    verify = sub.add_parser("verify")
    verify.add_argument("uid")
    current = sub.add_parser("current", help="choose a returned revision and preserve the earlier working version")
    current.add_argument("uid", help="working file UID")
    current.add_argument("--from", dest="candidate_uid", required=True, help="revision candidate UID")
    current.add_argument("--confirm-audience", action="store_true",
                         help="acknowledge showing narrower candidate content to the working file's readers")
    decline = sub.add_parser("decline", help="record a declined revision candidate")
    decline.add_argument("uid", help="revision candidate UID")
    revision = sub.add_parser("revision", help="explicitly mark a filed file as a revision candidate")
    revision.add_argument("uid", help="file UID")
    revision.add_argument("--of", dest="working_uid", required=True, help="working file UID")
    bring = sub.add_parser("bring", help="bring named files into the project and file them now; preview inferred "
                                         "files and folders; move a preview only on --confirm <token> <path>...",
                           description=NAMED_MEANS)
    bring.add_argument("project")
    bring.add_argument("--named", action="append", default=[],
                       help="move and file now, unasked: only a name or path the person literally gave, or a file they "
                            "selected (a folder is still previewed)")
    bring.add_argument("--inferred", action="append", default=[],
                       help="preview, moving nothing: anything you found or resolved from a description, and every "
                            "folder")
    bring.add_argument("--confirm", metavar="TOKEN",
                       help="only after the person's yes: the preview's token, followed by the previewed paths")
    bring.add_argument("--json", action="store_true")
    bring.add_argument("--close-unresolved", metavar="ATTEMPT_ID",
                       help="only at the person's explicit direction: close an unknowable interrupted move, leaving files untouched")
    args, extras = parser.parse_known_args(argv)
    if extras and args.verb != "bring":
        parser.error("unrecognized arguments: " + " ".join(extras))
    root = args.studio.resolve()
    renderer = _tool("81e168d6")
    if args.verb == "bring":
        # Before the index lock every other verb takes: a preview takes no lock and writes nothing (AC2).
        from lib import project_bring
        try:
            return project_bring.main(root, args, extras, resolve_project=resolve_project, renderer=renderer)
        except Exception as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 1
    if args.verb == "new" and (args.named or args.inferred):
        return new_then_bring(root, args, renderer)
    try:
        with index_surfaces.index_write_lock(root):
            index = renderer.source_index(root)
            if args.verb in {"current", "decline"}:
                from lib import project_revisions
                receipt = project_revisions.decide(root, args.verb, args.uid,
                    candidate_uid=getattr(args, "candidate_uid", None), slug=args.actor,
                    confirm_audience=getattr(args, "confirm_audience", False))
                print(json.dumps(receipt, ensure_ascii=False))
                return 0
            if args.verb == "revision":
                from lib import pair_move
                receipt = pair_move.mark_revision(root, args.uid, args.working_uid, actor=args.actor)
                print(json.dumps(receipt, ensure_ascii=False))
                return 0
            if args.verb in {"new", "adopt"}:
                from lib.project_creation import new_project, adopt_project
                actor, slug = actor_identity(root, args.actor, index)
                if args.verb == "new":
                    result = new_project(root, args.title, args.member_of, args.slug,
                                         args.distinct, actor, slug, renderer, index)
                else:
                    project = resolve_project(root, args.project, renderer, index)
                    result = adopt_project(root, project, args.slug, actor, slug, renderer, index)
                print(json.dumps(result))
                return 0
            if args.verb in {"milestone", "verify"}:
                from lib import project_milestones
                actor, slug = actor_identity(root, args.actor, index)
                if args.verb == "verify":
                    print(project_milestones.verify(root, args.uid, actor, index))
                    return 0
                if args.abandon:
                    receipt = project_milestones.abandon(root, args.uid, args.name, actor, slug, index,
                                                         require_writable=require_writable)
                    print(json.dumps(receipt, ensure_ascii=False))
                    return 0
                receipt = project_milestones.mark(root, args.uid, args.name, actor, slug, index,
                                                  require_writable=require_writable, freshen=_freshen)
                print(json.dumps(receipt, ensure_ascii=False))
                return 0
            project = resolve_project(root, args.project, renderer, index)
            if args.verb == "board":
                result = renderer.render_local_board(root, project)
                print(json.dumps(result))
                return 0
            if args.verb == "cite":
                from lib.project_citations import cite_record
                actor, slug = actor_identity(root, args.actor, index)
                uid, changed = cite_record(root, project, args.uid, args.why, actor, slug, renderer, index)
                receipt = dict(project=project, cited=uid, changed=changed,
                               persistence="uncommitted")
                try:
                    receipt['board'] = renderer.render_local_board(root, project)
                except Exception:
                    receipt['board_pending'] = True
                if changed:
                    from lib.orient_usage import _strict_emitter
                    _strict_emitter(root)("tropo.message.sent", "/tools/tropo-project", actor,
                                          "evergreen", data=dict(receipt, record_uid=project,
                                                                 body="Project cited known context."))
                print(json.dumps(receipt))
                return 0
            if bool(args.uid) == bool(args.url) or not args.why.strip():
                raise ValueError("supply one record UID or --url and a nonempty --why")
            from lib.open_work import is_closed
            if is_closed(index[project]):
                raise ValueError("link target must be a live project")
            actor, slug = actor_identity(root, args.actor, index)
            allowed, projection = renderer.project_visibility(root, project, index)
            visible = projection.filter_visible_uids([project], Viewer(actor))
            if not visible.ok or project not in visible.value:
                raise ValueError("project is outside actor visibility")
            if args.url:
                uid, changed = link_url(root, args.url, args.title, project, args.why, actor, slug, renderer, index)
            else:
                uid, changed = link_record(root, args.uid, project, args.why, actor, slug, renderer, index)
            # Re-read after mutation: new documents need the same audience test.
            current = renderer.source_index(root)
            allowed, _ = renderer.project_visibility(root, project, current)
            receipt = {"project": project, "changed": changed}
            if uid in allowed:
                why = next((r.get("why") for r in reversed(current[uid].get("relationships", []))
                            if isinstance(r, dict) and r.get("rel") == "member_of" and r.get("to") == project and r.get("why")), args.why)
                receipt.update(member=uid, why=why)
            if changed:
                from lib.orient_usage import _strict_emitter
                data = dict(receipt, record_uid=project, body="Project gained a member.")
                _strict_emitter(root)("tropo.message.sent", "/tools/tropo-project", actor,
                                      "evergreen", data=data)
            try:
                receipt["board"] = renderer.render_local_board(root, project)
            except Exception as exc:
                print(f"[WARN] project board: {exc}", file=sys.stderr)
            print(json.dumps(receipt))
            return 0
    except Exception as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
