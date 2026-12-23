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
import shlex
import sys
from urllib.parse import urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import governed_path, index_surfaces
from lib.project_inbox import _tool, _project_home
from lib.pruning_contract import parse_markdown_bytes
from lib.work_graph import patch_context_text, source_relations, plan_work_context, require_editable_work_source
from lib.viewer_projection import Viewer


def project_candidates(token, index):
    """Every project the token names: the project with that uid, else each whose folder or title it is."""
    if token in index and index[token].get("type") == "project":
        return [token]
    matches = []
    for uid, item in index.items():
        if item.get("type") != "project":
            continue
        home = item.get("original_path") or ""
        if token in {home, Path(home).name, str(item.get("title", ""))}:
            matches.append(uid)
    return matches


def outer_projects(seen, index):
    """`seen`, projects this caller may see, without the folder copies filed inside one of them. Filing a folder leaves a
    project record for it in the project's folder, often with the project's very name, and nobody naming the project means
    that copy. Left out is only a record that mirrors a folder (`mirror_of`) inside the home of a project that answers to the
    same name too, a home being `projects/<one folder>`; a copy inside another copy is not, and the caller is asked."""
    where = {uid: Path(index[uid].get("original_path") or "") for uid in seen}
    homes = {path for path in where.values() if len(path.parts) == 2 and path.parts[0] == "projects"}
    return [uid for uid in seen if not index[uid].get("mirror_of") or homes.isdisjoint(where[uid].parents)]


def several_projects(token, seen, index):
    """What to say when the caller may see more than one: only ever asked of projects already found visible to them."""
    return (f"project {token} names {len(seen)} projects: "
            + ", ".join(f"{uid} ({index[uid].get('original_path') or index[uid].get('title')})" for uid in seen)
            + ". Say which by its uid. Nothing was written.")


def resolve_project(root, token, renderer, index):
    matches = project_candidates(token, index)
    if len(matches) != 1:
        raise ValueError("project must name one governed project UID, folder or title")
    return matches[0]


def actor_identity(root, requested, index, roadmap=None):
    # Principal aliases and the sole-human default are the ordinary resolver.
    # A bound project agent is also an established actor in activation intake.
    # An agent acts as the identity the access authority knows (lib/agent_viewer.py, the one rule; f01516ae26fd): the
    # agent principal its `party_uid` names, in a Studio whose authority is installed; otherwise its record uid.
    from lib import agent_viewer
    if requested:
        for path in sorted((root / "vault/agents").glob("*.md")):
            snapshot = parse_markdown_bytes(path.read_bytes())
            row = governed_path.identifiers_as_text(dict(snapshot.frontmatter), snapshot.frontmatter_text)
            if requested in {row.get("uid"), row.get("agent")}:
                return agent_viewer.viewer_uid(root, row), str(row.get("agent") or row["uid"])
    return (roadmap or _tool("tropo-roadmap")).resolve_actor(root, requested)


def principals_named(roadmap, root, name):
    """The uids of the principals this name belongs to. Its `name`, and the title the founder mint writes
    ("<name> — Founder"), are compared as names (`name_key`). Its `slug` and `slug_aliases` are keys, matched as typed
    (case aside): a slug drops letters outside a-z, so read as a name it would let "Jos Ruiz" answer for José Ruiz. The
    slug "founder" is the mint's placeholder for a name with no such letters, and is nobody's."""
    from lib.project_decisions import name_key
    wanted, as_founder = name_key(name), name_key(f"{name} — Founder")
    found = []
    for fm in roadmap._principals(root):
        aliases = fm.get("slug_aliases") or []
        keys = [fm.get("slug"), *(aliases if isinstance(aliases, list) else [aliases])]
        if (name.casefold() in {str(key).casefold() for key in keys if key and str(key) != "founder"}
                or (fm.get("name") and name_key(fm.get("name")) == wanted)
                or name_key(fm.get("title")) == as_founder):
            found.append(str(fm.get("uid") or "").strip())
    return found


def standalone_studio(root):
    """True only when the access authority says this Studio is standalone; anything else, an error included, is not."""
    from lib import agent_viewer
    return agent_viewer.standalone_studio(root)


def answering_identity(root, requested, index):
    """Who answers a proposal, for `accept` and `decline` only (f0152774be54 AC7: the actor is a name given with
    --as): (viewer, slug). First the record every verb resolves; else the one principal the name belongs to;
    else, in a standalone Studio only, the name itself, with no record behind it. A uid that resolves to nothing, and a
    name several principals share, stay refused."""
    roadmap = _tool("tropo-roadmap")
    try:
        return actor_identity(root, requested, index, roadmap)
    except roadmap.JudgmentFailure:
        name = str(requested or "").strip()
        if not name or governed_path.is_governed_uid_shape(name):
            raise
        found = principals_named(roadmap, root, name)
        if len(found) > 1:
            raise roadmap.JudgmentFailure(f"--as {name!r} matches several principals ({', '.join(sorted(found))}). "
                                          "Name one by its UID.")
        if found:
            return found[0], name
        if not standalone_studio(root):
            raise roadmap.JudgmentFailure(f"--as {name!r} matches no principal's name or slug here, and a name "
                                          "without a record answers only in a Studio confirmed standalone. If there "
                                          "is a record, give its uid. Nothing was written.")
        return name, name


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


def refresh_board(root, project, renderer, slug,
                  words=lambda: ("the decision IS recorded", "Do not record it again.")):
    """After something is saved to the project (a decision, a proposal, a check): render its board and say how that
    went, apart from the save. A failure never reads as a failed save, because doing it again would write it twice
    (Argus A226, 8 December 2026). `words` is asked only after a failure: (what IS saved, what to do and not do)."""
    try:
        with contextlib.redirect_stdout(sys.stderr):  # the receipt stays the last line of stdout
            renderer.render_local_board(root, project)
    except (Exception, SystemExit) as exc:
        saved, again = words()
        print(f"WARN: {saved}; the project board was not refreshed ({exc}). Redraw it with:\n"
              f"  python3 vault/tools/tropo-project.py --as {shlex.quote(slug)} board {project}\n{again}",
              file=sys.stderr)
        return "not refreshed"
    return "refreshed"


#: The `checked` outcomes under which a source's receipt is saved.
_RECEIPT_SAVED = ("checked", "already checked", "not marked")


def settle_index(root, items):
    """A board redraw repairs lagging index rows, so each source is reported as it stands now, not as it stood before
    the redraw. A row that still lags, or cannot be looked at, stays pending."""
    from lib import project_check
    for item in items:
        if item.get("index") != "pending":
            continue
        try:
            follows = project_check.index_follows(root, item["source"])
        except Exception:  # noqa: BLE001 - unreadable is still pending
            follows = False
        if follows:
            item["index"] = "refreshed"
            item["said"] = (f"{item['source']}: checked; its index row, behind after the write, is refreshed now")


def checked_words(root, items):
    """What a failed redraw says after `checked`, source by source: saved, still pending, or not checked at all."""
    settle_index(root, items)
    saved = [item for item in items if item.get("outcome") in _RECEIPT_SAVED]
    clean = ", ".join(item["source"] for item in saved if item.get("index") != "pending")
    pending = ", ".join(item["source"] for item in saved if item.get("index") == "pending")
    refused = ", ".join(item["source"] for item in items if item.get("outcome") not in _RECEIPT_SAVED)
    again = []
    if clean:
        again.append(f"Do not check {clean} again.")
    if pending:
        again.append(f"Run the same checked command again for {pending}: its index row is still pending.")
    if refused:
        again.append(f"NOT checked: {refused}. Run the worksheet again for a current fingerprint; redrawing the board "
                     "does not check it.")
    return f"the check IS recorded for {', '.join(item['source'] for item in saved)}", " ".join(again)


def run_decisions(root, args, renderer):
    """`decisions <project> show [--json]` and `record --text --owner [--why]` (f0152774be54)."""
    from lib import project_decisions
    try:
        index = renderer.source_index(root)
        # The caller, resolved as every other verb resolves it; its read access to the project and its list is
        # checked before any row is read or written (Argus A225's ruling 4).
        # accept and decline also take a person by name, with or without a record (AC7).
        answering = args.decisions_verb in {"accept", "decline"}
        viewer, slug = (answering_identity if answering else actor_identity)(root, args.actor, index)
        # The name is resolved among the projects THIS CALLER may see only: a hidden project and a name that
        # matches nothing get the one refusal, naming only what the caller typed, and a hidden project sharing a
        # title with a visible one changes nothing for this caller (independent reads F4 and R4).
        seen = project_decisions.visible_among(root, viewer, project_candidates(args.project, index))
        if not seen:
            raise project_decisions.DecisionListError(
                f"project {args.project} {project_decisions.UNAVAILABLE}. Nothing was written.")
        seen = outer_projects(seen, index)
        if len(seen) > 1:
            raise ValueError(several_projects(args.project, seen, index))
        project = seen[0]
        if args.decisions_verb == "show":
            result = project_decisions.show(root, project, viewer=viewer, actor=args.actor or slug)
            print(json.dumps(result, ensure_ascii=False) if args.json else project_decisions.render_text(result))
            return 0
        if args.decisions_verb in {"propose", "checked", "check"}:
            return run_decision_step3(root, args, renderer, project, viewer, slug)
        if args.decisions_verb in {"accept", "decline"}:
            return run_decision_step4(root, args, renderer, project, viewer, slug)
        receipt = project_decisions.record(root, project, text=args.text, owner=args.owner, why=args.why,
                                           actor=slug, viewer=viewer)
        receipt["board"] = refresh_board(root, project, renderer, slug)
        if receipt.get("event_error"):   # AC21: the decision IS recorded and its change event is not: said, exit 1
            print(receipt["said"])
        print(json.dumps(receipt, ensure_ascii=False))
        return 1 if receipt.get("event_error") else 0
    except Exception as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


def run_facts(root, args, renderer):
    """`facts <project> observe | metric | record | check` (Argus f015e647b443): printed as ids and lines only."""
    import inspect
    from lib import project_decisions, project_facts
    try:
        index = renderer.source_index(root)
        viewer, slug = actor_identity(root, args.actor, index)
        seen = project_decisions.visible_among(root, viewer, project_candidates(args.project, index))
        if not seen:  # a hidden project and an unknown name get the same words
            raise project_facts.FactsError(f"project {args.project} {project_facts.UNAVAILABLE}. Nothing was written.")
        seen = outer_projects(seen, index)
        if len(seen) > 1:
            raise project_facts.FactsError(several_projects(args.project, seen, index))
        verb = args.facts_verb
        gesture = getattr(project_facts, verb)   # each flag's dest is the name of the library's parameter
        wanted = set(inspect.signature(gesture).parameters) - {"root", "project_uid", "actor", "viewer"}
        result = gesture(root, seen[0], actor=viewer, viewer=viewer,
                         **{key: value for key, value in vars(args).items() if key in wanted})
        if verb == "show":   # a reading for the caller alone: nothing is written
            print(json.dumps(result, ensure_ascii=False) if args.json else project_facts.render_show(result))
            return 0
        if result["created_list"]:  # the project gained a member: its board names it (observe and metric only)
            result["board"] = refresh_board(root, seen[0], renderer, slug, lambda: (
                f"the {'observation' if verb == 'observe' else verb} IS recorded",
                "Do not observe it again." if verb == "observe" else "Do not add it again."))
        said = {"observe": "{outcome} {observation}: {source} lines {first_line}-{last_line}",
                "metric": "{outcome} metric {metric} (question {question_id})",
                "record": "{outcome} fact {fact} for metric {metric}" + (", replacing {replaces}"
                                                                          if result.get("replaces") else ""),
                "check": "{outcome} check {check} of fact {fact}: {result}"}[verb]
        print(json.dumps(result, ensure_ascii=False) if args.json else
              (said + ", in facts list {facts_list} of project {project} (request {request_id})").format(**result))
        return 0
    except Exception as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


def run_decision_step3(root, args, renderer, project, viewer, slug):
    """`decisions <project> propose`, `checked` and the check lane's worksheet `check` (f0152774be54 step 3)."""
    from lib import project_decisions
    if args.decisions_verb == "check":
        from lib import project_check
        argv = [item for uid in args.source for item in ("--source", uid)]
        argv += ["--unchecked"] if args.unchecked else []
        return project_check.main(argv + ["--as", args.actor or slug], root=root, project=project)
    if args.decisions_verb == "propose":
        outcome = project_decisions.propose(
            root, project, replaces=args.replaces, text=args.text, source=args.source, first_line=args.first_line,
            last_line=args.last_line, why=args.why, actor=slug, viewer=viewer, owner=args.owner)
        if outcome.get("said"):
            print(outcome["said"])
        if outcome.get("date_warning"):  # Argus A226: said, and the proposal stands; its owner sees it on show
            print(f"WARNING: {outcome['date_warning']} Proposal {outcome['row']} is written and waits for that owner, "
                  f"who sees this chronology with it in `decisions {project} show`.")
        if outcome.get("receipt_note"):  # Argus A226: filed after its source's check closed; said, and it stands
            print(f"NOTE: {outcome['receipt_note']}")
        outcome["board"] = refresh_board(root, project, renderer, slug, lambda: proposed_words(outcome))
        print(json.dumps(outcome, ensure_ascii=False))
        # A row written whose required owner message, or change event (AC21), was not: not done, and not REFUSED
        # either (the row stands).
        return 1 if outcome.get("message_error") or outcome.get("event_error") else 0
    if len(args.fingerprint) != len(args.source):
        raise ValueError("checked needs one --fingerprint for each --source, in the same order (the worksheet prints "
                         "each source's close command with its fingerprint). Nothing was written.")
    result = project_decisions.checked(root, project, sources=list(zip(args.source, args.fingerprint)),
                                       actor=slug, viewer=viewer)
    if not result.get("decision_list"):
        print(f"project {project}: {project_decisions.NOT_NAMED}; each receipt names no list, rows or proposals")
    if any(item.get("outcome") in ("checked", "already checked") for item in result["sources"]):
        result["board"] = refresh_board(root, project, renderer, slug, lambda: checked_words(root, result["sources"]))
        settle_index(root, result["sources"])
    for item in result["sources"]:  # said after the redraw: what is true when the command ends
        if item.get("said"):
            print(item["said"])
        if item.get("receipt_note"):
            print(f"NOTE: {item['receipt_note']}")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if all(item.get("outcome") in ("checked", "already checked", "not marked") and item.get("index") != "pending"
                    for item in result["sources"]) else 1


def settled_words(outcome):
    """What a failed redraw says after `accept` or `decline`: what IS saved, then what to do about the gesture. With the
    owner message still open the two recoveries are told apart (Argus A226): the same command answers the message and
    changes no row; the board command only redraws."""
    row = outcome.get("row")
    if outcome.get("outcome") in ("accepted", "already accepted"):
        verb, saved = "accept", f"proposal {row} IS accepted"
        if outcome.get("superseded"):
            saved += f" and decision {outcome['superseded']} IS superseded"
    else:
        verb, saved = "decline", f"proposal {row} IS declined"
    if outcome.get("message_error"):
        return saved, ("The board command only redraws; it does not answer the owner message. To answer it, run the "
                       f"same {verb} command again: it changes no row.")
    return saved, f"Do not {verb} {row} again."


def proposed_words(outcome):
    """What a failed redraw says after `propose`; an unsent owner message is finished by the same propose."""
    if outcome.get("message_error"):
        return "the proposal IS recorded", ("The board command only redraws; it does not send the owner message. To "
                                            "send it, run the same propose command again: it writes no second proposal.")
    return "the proposal IS recorded", "Do not propose it again."


def run_decision_step4(root, args, renderer, project, viewer, slug):
    """`decisions <project> accept --proposal <row>` and `decline --proposal <row> --reason` (f0152774be54 step 4)."""
    from lib import project_decisions
    if args.decisions_verb == "accept":
        outcome = project_decisions.accept(root, project, proposal=args.proposal, actor=slug, viewer=viewer,
                                           asserted=args.actor)
    else:
        outcome = project_decisions.decline(root, project, proposal=args.proposal, reason=args.reason, actor=slug,
                                            viewer=viewer, asserted=args.actor)
    outcome["board"] = refresh_board(root, project, renderer, slug, lambda: settled_words(outcome))
    print(outcome["said"])  # after the redraw: what is true when the command ends
    print(json.dumps(outcome, ensure_ascii=False))
    # Rows changed whose owner message could not be answered, or whose change event (AC21) was not sent: not done,
    # and not REFUSED either (the rows stand).
    return 1 if outcome.get("message_error") or outcome.get("event_error") else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('---', 2)[-1].strip())
    parser.add_argument("--studio", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--as", dest="actor")
    sub = parser.add_subparsers(dest="verb", required=True)
    board = sub.add_parser("board")
    board.add_argument("project")
    from lib.project_bring import NAMED_MEANS
    from lib.project_creation import NEW_SETUP
    new = sub.add_parser("new", help="create a project. " + NEW_SETUP, description=NEW_SETUP + " " + NAMED_MEANS)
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
    resume = sub.add_parser("continue", help="continue one project: file the drops in its inbox, then render its "
                                             "board; says why any drop is still pending, with the command to retry")
    resume.add_argument("project")
    # Dev-spec f0152774be54: a project's decision list. show, record, propose (a change, or a new decision), checked, the check
    # lane's worksheet (check, f01588146fda), and accept and decline (step 4). No supersede verb: accept supersedes.
    decisions = sub.add_parser("decisions", help="the project's decision list: show it, or record a decision")
    decisions.add_argument("project")
    decision_verbs = decisions.add_subparsers(dest="decisions_verb", required=True)
    decisions_show = decision_verbs.add_parser("show", help="every decision with its owner, status, reason, "
                                                            "evidence and in-force period")
    decisions_show.add_argument("--json", action="store_true")
    decisions_record = decision_verbs.add_parser(
        "record", help="one accepted decision; in a project that names no decision list, creates and names it first")
    decisions_record.add_argument("--text", required=True, help="the decision, in the decider's words")
    decisions_record.add_argument("--owner", required=True, help="who owns the decision")
    decisions_record.add_argument("--why", default=None, help="one line of reason")
    decisions_propose = decision_verbs.add_parser(
        "propose", help="one proposed change to an accepted decision (--replaces), or one proposed new decision, "
                        "citing the lines of a filed source; one message to its owner")
    decisions_propose.add_argument("--replaces", default=None,
                                   help="the accepted decision row this would replace; omit it to propose a new "
                                        "decision, citing at most five lines")
    decisions_propose.add_argument("--owner", default=None,
                                   help="a new decision's owner (default: the project's owner); not with --replaces")
    decisions_propose.add_argument("--text", required=True, help="the decision as the source would change it")
    decisions_propose.add_argument("--source", required=True, help="the filed source's uid")
    decisions_propose.add_argument("--first-line", required=True, help="the first cited line, as the reader numbers it")
    decisions_propose.add_argument("--last-line", required=True, help="the last cited line, inclusive")
    decisions_propose.add_argument("--why", required=True, help="one line of reason")
    decisions_checked = decision_verbs.add_parser(
        "checked", help="close the check of a filed source with its receipt, whether or not anything was proposed")
    decisions_checked.add_argument("--source", action="append", required=True,
                                   help="a filed source's uid; repeat with its own --fingerprint for several")
    decisions_checked.add_argument("--fingerprint", action="append", default=[],
                                   help="the content sha256 the worksheet printed for that source, in the same order")
    decisions_check = decision_verbs.add_parser(
        "check", help="lay a filed source beside the project's decisions (read-only), or list unchecked sources")
    decisions_check.add_argument("--source", action="append", default=[])
    decisions_check.add_argument("--unchecked", action="store_true")
    decisions_accept = decision_verbs.add_parser(
        "accept", help="the proposal's owner or the Studio principal accepts an open proposal: it becomes accepted and "
                       "the decision it replaces becomes superseded, in one step")
    decisions_accept.add_argument("--proposal", required=True, help="the proposed row to accept")
    decisions_decline = decision_verbs.add_parser(
        "decline", help="the proposal's owner or the Studio principal declines an open proposal, with a reason; the "
                        "decision it would replace is not changed")
    decisions_decline.add_argument("--proposal", required=True, help="the proposed row to decline")
    decisions_decline.add_argument("--reason", required=True, help="why it is declined, in one line")
    for leaf in (decisions_show, decisions_record, decisions_propose, decisions_checked, decisions_check,
                 decisions_accept, decisions_decline):
        # After the verb, as the spec writes the commands; SUPPRESS keeps a --as given before the verb.
        answers = leaf in (decisions_accept, decisions_decline)
        leaf.add_argument("--as", dest="actor", default=argparse.SUPPRESS,
                          help="the name of the person who answered: the decision's owner or the Studio principal"
                               if answers else "the acting agent or principal")
    # Argus f015e647b443: the project's facts list. Part A built `observe`; Part B1 `metric`, `record` and `check`.
    facts = sub.add_parser("facts", help="the project's facts list: metrics, observations, fact revisions, checks")
    facts.add_argument("project")
    leaves = facts.add_subparsers(dest="facts_verb", required=True)
    observe = leaves.add_parser(
        "observe", help="one statement or figure from a filed source, in its own words, read by the evidence reader")
    observe.add_argument("--source", required=True, help="the filed source's uid")
    observe.add_argument("--first", required=True, help="the first cited line, as the reader numbers it")
    observe.add_argument("--last", required=True, help="the last cited line, inclusive (at most 65 lines)")
    observe.add_argument("--claim", required=True, help="the statement or figure, copied exactly from those lines")
    observe.add_argument("--source-date", default=None, help="the source's own date, when known")
    observe.add_argument("--source-date-basis", default=None, choices=["stated", "inferred", "unknown"])
    observe.add_argument("--request-id", default=None, help="names this request, so a retry writes nothing twice")
    observe.add_argument("--json", action="store_true")
    observe.add_argument("--as", dest="actor", default=argparse.SUPPRESS, help="the acting agent or principal")
    observe.add_argument("--metric", default=None, help="the metric it bears on, if any: one the list already has")
    for name, text, flags in (   # `:` names a dest; a flag ending ? is optional, * repeatable, any other required
            ("metric", "one question on one basis, its unit and when its next value is due; never edited", (
                ("--id:metric_id", "the metric's stable id"), ("--question", "the question, in a person's words"),
                ("--basis", "what it counts and what it leaves out"), ("--unit", "the unit of its values"),
                ("--question-id?", "shared by every basis of one question (default: --id)"),
                ("--due-date?", "YYYY-MM-DD the next value is due"), ("--due-event?", "the event it follows"))),
            ("record", "a fact revision: a value, its support, and one sentence on what changed", (
                ("--metric", "the metric it answers"), ("--period", "the period it covers"), ("--value", "as given"),
                ("--as-of", "YYYY-MM-DD it is true for"), ("--origin", "decision, document, told or estimate"),
                ("--change", "one plain sentence: what changed and why"),
                ("--observation:observations*", "a supporting observation (repeat for more)"),
                ("--holds-on?", "the accepted decision row it depends on"), ("--replaces?", "the revision it revises"),
                ("--note?", "its inputs, or what it leaves out"))),
            ("check", "an independent check of one exact fact revision against its support", (
                ("--fact", "the revision"), ("--outcome", "yes or failed"), ("--reason?", "why; needed if failed"))),
            ("show", "every current fact of one question, each with its basis, lines, check and freshness", ())):
        leaf = leaves.add_parser(name, help=text)
        if name == "show":   # `show core` is `show --question core`: one of the two, never both
            one = leaf.add_mutually_exclusive_group(required=True)
            one.add_argument("--question", default=None, help="words of the question, or its question or metric id")
            one.add_argument("asked", nargs="?", metavar="id", default=None, help="the question id, metric id or quoted words, given bare")
        for flag, what in flags:
            option, _, dest = flag.rstrip("?*").partition(":")
            leaf.add_argument(option, dest=dest or None, required=flag[-1] not in "?*", help=what,
                              **({"action": "append", "default": []} if flag.endswith("*") else {"default": None}))
        if name != "show":   # show writes nothing, so it names no request
            leaf.add_argument("--request-id", default=None, help="names this request, so a retry writes nothing twice")
        leaf.add_argument("--json", action="store_true")
        leaf.add_argument("--as", dest="actor", default=argparse.SUPPRESS, help="the acting agent or principal")
    args, extras = parser.parse_known_args(argv)
    if getattr(args, "asked", None) is not None:
        args.question = args.asked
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
    if args.verb == "continue":
        # Before the index lock, as bring: a shared checkout syncs first (f015fd5ec9ab).
        from lib import project_continue
        try:
            return project_continue.run_continue(root, args.project, args.actor, resolve_project=resolve_project,
                                                 renderer=renderer)
        except Exception as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 1
    if args.verb == "new" and (args.named or args.inferred):
        return new_then_bring(root, args, renderer)
    if args.verb == "decisions":
        # Outside the index lock the other verbs hold for their whole run. show takes no lock. record takes the
        # index lock only when the project names no list (looking again under it before creating one), the list's
        # own lock for the write, and refreshes the rows index after both.
        return run_decisions(root, args, renderer)
    if args.verb == "facts":  # outside the index lock, as decisions: observe takes it only to create the list
        return run_facts(root, args, renderer)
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
                return 1 if result.get("index_pending") else 0  # the board is written; an index row is not yet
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
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged); it runs the crew guard first
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
