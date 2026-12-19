"""The one writer of a governed import pair: a source file's sidecar and its vault entry.

Importer v2, dev-spec f0150d693472: AC2 (one writer on every create path) and the first sentence of AC5 (no half pair).

ONE DICT, TWO FILES. The sidecar and the entry are rendered from one metadata dict (`pair_metadata`): the title, owner,
description, tags, relations, scope, source hashes and parent folder that describe the record, and the handles each
file carries (the source path the sidecar holds relative to itself and the entry relative to the Studio, sizes, dates).
Two renderers that each took their own arguments are how the walker's two create paths came to write different pairs
for one file: its reconcile path wrote no description and no style record. Every create path calls `write_pair`.

ATOMIC AS A PAIR. Both files are written to temporary files beside their final names and then renamed into place, the
sidecar first. The sidecar is the authority and the entry is derived from it, so that is the order a crash between the
two renames can be repaired from: a sidecar without its entry can be re-rendered, an entry without its sidecar has lost
its authority. A failure placing the entry rolls the sidecar back (removed, or its prior bytes put back), so no half
pair is left; if the rollback itself fails, `PairWriteError` names the half pair and the cure. A failure after both
files are placed (the index row, the member line) leaves the pair whole and reaches the caller, who reports it.

THE INDEX ROW goes through the caller's sealed router (the walker's `_route_index_row`, which writes through
`lib.index_surfaces.route_record` and records a refused row by name). Nothing here opens an index file for writing.

THE QUOTING IS THE CALLER'S. The renderers take the caller's helpers (`RenderHelpers`: its scalar quoting, its style
block, its content-class policy and its link form) when they are called. There is one quoting rule in the tree, the
walker's `_yaml_str`, and a caller that patches it on the walker reaches every byte rendered here.

WHERE THE ENTRY LIVES is resolved through `lib.governed_path`: an entry that already carries the uid, under any slug,
is written where it is, whatever the readable-filenames switch says now (nothing is renamed); two files claiming the
uid raise `AmbiguousGovernedPath` before anything is staged. A NEW entry takes `governed_path.mint_basename` (v1.106
item 7, task f01566e2bc2a, Argus 4213): `<slug>-<uid>.md` with the switch on, `<uid>.md` with it off. The slug source
is the source file's name without its extension for a projection (`source_slug_title`), and the folder record's
title, which is the folder's name, for a folder mirror. The folder mirror's Members links name each member's file as
it is named.

TAGS AND RELATIONS (phase 3, Talos T110's ruling 1) are the capsule's existing optional fields, rendered from the dict:
tags as a block list; a relation as {rel, to, note}, the shape the indexer reads as an edge. None of either renders
nothing new, so a path that passes none writes the bytes it always wrote. A shape the writer cannot render is refused.

THE FOLDER RECORD (phase 3, ruling 2) is a pair of its own: the on-disk marker `<folder>/.tropo-studio/.tropo-folder.md`
(the authority) and its vault mirror (derived), rendered from one folder dict (`folder_metadata`: class, description,
parent, tags, relations, owner, scope and the stamps) by `write_folder`, staged, the marker placed first and rolled back
if the mirror cannot be placed, then the mirror's index row through the caller's sealed router. `rebuild_members`
rewrites a mirror's Members section, the member line, only when it changes, stamping the editor the caller names. The
walker keeps its own folder writers (write_folder_marker, write_folder_mirror) for its own paths; with the walker's
values this marker is the walker's byte for byte (pinned by the suite). A folder's relations are written under the
project capsule's own typed-edge field, `relationships`; the marker, like the sidecar, holds no scope.

ARCHIVING A REPLACED RECORD (phase 6, AC14): `supersede_entry` marks the entry of a current record that a
`legacy: replace` displaced (with --confirm-replace-current) `status: superseded` with `superseded_by` the new uid,
never deleting it; the caller's targeted refresh moves its row to the archive surface.

The values a caller passes are its own: this module writes what the dict says and supplies no owner, scope, title or
relation of its own. Python 3.9 floor.
"""

from __future__ import annotations

import itertools
import json
import os
import re
from collections import namedtuple
from pathlib import Path

from lib import governed_path
from lib import import_owner
from lib import index_surfaces

#: The governed home an entry lives in.
ENTRY_HOME = "vault/files"
if ENTRY_HOME not in governed_path.GOVERNED_HOMES:  # pragma: no cover - a renamed home must fail loudly here
    raise RuntimeError(f"{ENTRY_HOME} is not a governed home")

#: The current index surface. Its existence gates the entry's row, as it always has: a Studio with no index yet gets
#: its rows from the first full rebuild.
INDEX_RELPATH = f"vault/{index_surfaces.CURRENT_INDEX_NAME}"

#: The one metadata dict. The first ten are the record's description (AC2's title, owner, description, tags,
#: relations, scope, hashes and parent); the rest are the handles and stamps each file carries.
PAIR_KEYS = (
    "uid", "title", "owner", "description", "tags", "relations", "scope", "source_hash", "hash_function", "parent",
    "work_project", "content_sha256",
    "derived_from", "version_role", "milestone_label", "revision_state",
    "decision_check", "source_date", "source_date_basis",  # the check at filing (f01588146fda): CHECK_KEYS
    "decision_check_version", "decision_check_receipt", "decision_check_exempt",
    "declared_audience",    # a milestone's: the audience fields (extraction_scope, segment*, access*) its source's sidecar DECLARES, copied as written; none renders nothing
    "source_filename", "source_size_bytes", "source_mtime",
    "sidecar_source_path",  # the source, relative to the sidecar (`../<name>`): what the sidecar's source_path holds
    "source_path",          # the source as the Studio stores it (studio-relative, or absolute under a mount)
    "original_path",
    "sidecar_ref",          # the sidecar as the Studio stores it: the entry's source_sidecar
    "entry_relpath",        # where the entry lives; write_pair sets it from the resolved path
    "governance", "original_styles", "mount_uid", "mount_relpath", "status",
    "created", "created_by", "modified", "modified_by", "schema_version",
)
_DEFAULTS = {
    "description": "", "tags": (), "relations": (), "governance": "tier-1-sidecar", "status": "active",
    "schema_version": 2,
}

#: The caller's helpers: quote(value) -> a YAML scalar; styles_yaml(dict) -> the original_styles block;
#: content_class(source_path, fields) -> the content class; link(ref) -> the link target in an entry's body.
RenderHelpers = namedtuple("RenderHelpers", ("quote", "styles_yaml", "content_class", "link"))

#: What write_pair wrote. `indexed` is the router's answer (True written, False refused and recorded by the router),
#: or None when no row was due.
PairWrite = namedtuple("PairWrite", ("uid", "sidecar_path", "entry_path", "indexed"))

#: A value written bare when it is a plain token, quoted otherwise (owner, scope and the editor stamps).
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

#: The count in a temporary file's name (see _stage).
_STAGE_COUNT = itertools.count()

#: The entry's relations line when it has none: the line the walker's entries have always carried.
_NO_RELATIONS = "relations: []\n"


class PairWriteError(OSError):
    """The entry could not be placed and the sidecar could not be rolled back: a half pair is on disk, named here."""


def patch_location(path, updates, *, link=None):
    """Replace location fields while preserving every other field and the body."""
    raw = path.read_bytes()
    rendered = location_bytes(raw, updates, link=link)
    if rendered != raw:
        _place(_stage(path, rendered), path)


def location_bytes(raw, updates, *, link=None):
    """Pure relocation render, also used to pin replay's accepted byte states."""
    import yaml
    from lib.pruning_contract import parse_markdown_bytes
    parsed = parse_markdown_bytes(raw)
    metadata = dict(parsed.frontmatter)
    for key, value in updates.items():
        if value is None:
            metadata.pop(key, None)
        else:
            metadata[key] = value
    if metadata == parsed.frontmatter:
        return raw
    body = parsed.body.decode()
    # These are generated source handles, not user-authored prose. Keep them
    # consistent with the fields so clicking a moved record opens its original.
    for field, label in (('source_path', 'Source'), ('source_sidecar', 'Sidecar')):
        if field in updates and field in parsed.frontmatter and link:
            value = updates[field]
            body = re.sub(rf'^\*\*{label}:\*\* .*$',
                          lambda _m: f'**{label}:** [{value}]({link(value)})', body, flags=re.MULTILINE)
    if 'source_path' in updates and 'Governs `' in body:
        body = re.sub(r'^Governs `.*?` in folder-project `.*?`\.$',
                      lambda _m: f"Governs `{updates['source_path']}` in folder-project `{metadata['member_of'][0]}`.",
                      body, flags=re.MULTILINE)
    if 'folder_marker_path' in updates and parsed.frontmatter.get('folder_marker_path'):
        body = body.replace('`' + parsed.frontmatter['folder_marker_path'] + '`',
                            '`' + updates['folder_marker_path'] + '`')
    # Preserve untouched fields byte for byte. Existing import readers consume
    # one-line quoted scalars and indented lists, not PyYAML's folded/default
    # layout. Only changed top-level fields are rendered in that same grammar.
    class LocationDumper(yaml.SafeDumper):
        def increase_indent(self, flow=False, indentless=False):
            return super().increase_indent(flow, False)
    LocationDumper.add_representer(str, lambda dumper, value: dumper.represent_scalar(
        'tag:yaml.org,2002:str', value, style='"'))
    LocationDumper.add_representer(dict, lambda dumper, value: yaml.nodes.MappingNode(
        'tag:yaml.org,2002:map', [(yaml.nodes.ScalarNode('tag:yaml.org,2002:str', str(key)),
                                dumper.represent_data(item)) for key, item in value.items()], flow_style=False))
    header = parsed.frontmatter_text
    nodes = yaml.compose(header).value
    spans = {key.value: (key.start_mark.index, nodes[i + 1][0].start_mark.index if i + 1 < len(nodes) else len(header))
             for i, (key, _value) in enumerate(nodes)}
    edits, additions = [], []
    for key in updates:
        # Presence counts as well as value: removing a key whose value is null (`source_date: null`) is a change,
        # though both "values" read None (second review of the check at filing's fix round, F3).
        if (key in parsed.frontmatter) == (key in metadata) and parsed.frontmatter.get(key) == metadata.get(key):
            continue
        # Keys are plain tokens; values use the quoted/indented import grammar.
        rendered_field = '' if key not in metadata else key + ':' + yaml.dump(
            {key: metadata[key]}, Dumper=LocationDumper, sort_keys=False,
            allow_unicode=True, width=10**9).split(':', 1)[1].rstrip('\n')
        if key in spans:
            start, end = spans[key]
            suffix = '\n' if header[start:end].endswith('\n') and rendered_field else ''
            edits.append((start, end, rendered_field + suffix))
        elif rendered_field:
            additions.append(rendered_field)
    for start, end, replacement in sorted(edits, reverse=True):
        header = header[:start] + replacement + header[end:]
    if additions:
        header = header.rstrip('\n') + '\n' + '\n'.join(additions)
    rendered = ('---\n' + header.rstrip('\n') + '\n---\n' + body).encode()
    if parse_markdown_bytes(rendered).frontmatter != metadata:
        raise ValueError('relocation metadata did not round-trip; nothing written')
    return rendered


def patch_pair(sidecar_path, entry_path, updates, *, link=None, sidecar_only=None) -> bool:
    """Change fields on BOTH files of one existing pair as one write (dev-spec f01588146fda AC10): the pair's
    sidecar and entry are each rendered with `updates` (`location_bytes`, every other field and the body kept), both
    are staged before either is placed, the sidecar is placed first, and a failure placing the entry puts the
    sidecar's prior bytes back. So a fault between the two files leaves both with the old values or both with the
    new ones, never one of each: the discipline `write_pair` keeps for a whole pair, for a patch. Patching the sidecar
    and then the entry with two `patch_location` calls is the two-homes shape this exists to replace.

    `sidecar_only`: fields the sidecar (the authority) gains in the SAME write and the entry never carries, because
    the index reads the entry (the scoped decision-check receipt: f01588146fda, second independent read F6).

    Returns False when neither file would change (no byte is written)."""
    sidecar_path, entry_path = Path(sidecar_path), Path(entry_path)
    sidecar_raw, entry_raw = sidecar_path.read_bytes(), entry_path.read_bytes()
    sidecar_new = location_bytes(sidecar_raw, {**updates, **(sidecar_only or {})}, link=link)
    entry_new = location_bytes(entry_raw, updates, link=link)
    if sidecar_new == sidecar_raw and entry_new == entry_raw:
        return False
    staged = []
    try:
        staged.append(_stage(sidecar_path, sidecar_new))
        staged.append(_stage(entry_path, entry_new))
    except BaseException:
        _discard(staged)
        raise
    try:
        _place(staged[0], sidecar_path)
    except BaseException:
        _discard(staged)
        raise
    try:
        _place(staged[1], entry_path)
    except BaseException as failure:
        _discard([staged[1]])
        _roll_back(sidecar_path, sidecar_raw, failure)
        raise
    return True


def pair_metadata(**values) -> dict:
    """The one metadata dict both files are rendered from. An unknown key is refused (a typo is not a field)."""
    unknown = sorted(set(values) - set(PAIR_KEYS))
    if unknown:
        raise TypeError(f"pair_metadata() got unknown key(s) {unknown}; the pair's keys are {list(PAIR_KEYS)}")
    if not values.get("uid"):
        raise TypeError("pair_metadata() needs the record's uid")
    meta = {key: values.get(key, _DEFAULTS.get(key)) for key in PAIR_KEYS}
    _listed(meta, "tags", "relations")
    return meta


def _listed(meta: dict, *keys) -> None:
    """None or an empty value is the empty list, a list or tuple is copied; anything else is kept as it came, for the
    renderer to refuse by its shape (a string is not a list of its characters)."""
    for key in keys:
        value = meta[key]
        if not value and not isinstance(value, str):
            meta[key] = []
        elif isinstance(value, (list, tuple)):
            meta[key] = list(value)


#: What a relation carries (the manifest's shape, which the indexer reads as an edge: rel, then to).
RELATION_KEYS = ("rel", "to", "note")


def _renderable_relation(relation) -> bool:
    return (isinstance(relation, dict) and set(relation) <= set(RELATION_KEYS)
            and all(isinstance(relation.get(key), str) and relation.get(key) for key in ("rel", "to"))
            and ("note" not in relation or (isinstance(relation["note"], str) and bool(relation["note"]))))


def _refuse_unrenderable(meta: dict, edges: str = "relations") -> None:
    """Tags and relations are rendered (importer v2 phase 3, Talos T110's ruling 1). What is still refused, never
    dropped and never rendered in part, is a shape the writer cannot render: tags that are not a list of non-empty
    words, and a relation that is not a mapping of a non-empty `rel` and `to` with an optional non-empty `note`."""
    tags = meta.get("tags")
    if not (isinstance(tags, list) and all(isinstance(tag, str) and tag for tag in tags)):
        raise ValueError(f"the pair writer cannot render tags {tags!r}: tags are a list of non-empty words")
    relations = meta.get("relations")
    if not (isinstance(relations, list) and all(_renderable_relation(relation) for relation in relations)):
        raise ValueError(
            f"the pair writer cannot render {edges} {relations!r}: a relation is a mapping of a non-empty rel and to, "
            f"and an optional non-empty note, and nothing else")


def _tag_lines(meta: dict, quote) -> str:
    """The tags as a block list, or nothing when there are none (the bytes the walker's paths have always written)."""
    if not meta["tags"]:
        return ""
    return "tags:\n" + "".join(f"  - {quote(tag)}\n" for tag in meta["tags"])


def _relation_lines(relations, quote, key: str = "relations") -> str:
    """The relations as a block list of {rel, to, note}, or nothing when there are none."""
    if not relations:
        return ""
    lines = [f"{key}:\n"]
    for relation in relations:
        lines.append(f"  - rel: {quote(relation['rel'])}\n    to: {quote(relation['to'])}\n")
        if relation.get("note"):
            lines.append(f"    note: {quote(relation['note'])}\n")
    return "".join(lines)


def _body_text(value) -> str:
    return str(value).replace("`", "'").replace("\n", " ")


def _relations_body(relations) -> str:
    """The entry body's list of its relations. Each target is code, not a link, so the body adds no edge of its own
    beside the one the frontmatter declares."""
    if not relations:
        return "(none yet)"
    lines = []
    for relation in relations:
        line = f"- {_body_text(relation['rel'])} `{_body_text(relation['to'])}`"
        if relation.get("note"):
            line += f": {_body_text(relation['note'])}"
        lines.append(line)
    return "\n".join(lines)


def _bare_or_quoted(value, quote) -> str:
    """A plain token bare, unless a YAML reader would retype it (`false`, `null`, `00123456`: the owner, the editor stamps and the scope are names a person
    chooses): `lib/import_owner.yaml_scalar`, the one helper, writes those quoted (Metis G152 1570, AC3). Anything else goes through `quote`."""
    text = str(value)
    return import_owner.yaml_scalar(text) if _TOKEN.fullmatch(text) else quote(text)


def default_entry_relpath(uid: str) -> str:
    """The untitled governed name of an entry: `vault/files/<uid>.md`."""
    return f"{ENTRY_HOME}/{governed_path.governed_filename(uid, None)}"


def source_slug_title(source_filename):
    """The slug source of a projection: its source file's name without the extension ("Plant Sale Plan.md" gives
    "Plant Sale Plan"; the title the entry carries keeps the extension, which would slug to `plant-sale-planmd`).
    A name that is all extension (".env") is kept whole. None when there is no name."""
    if not source_filename:
        return None
    name = Path(str(source_filename)).name
    return Path(name).stem or name


def sidecar_entry_claim(sidecar, uid: str):
    """The entry file name a sidecar says its entry has (its `Vault projection at \\`vault/files/<name>\\`` line), when
    that name carries `uid` (`<uid>.md` or `<slug>-<uid>.md`); else None. For a writer re-creating a missing entry
    from its sidecar: the sidecar is the authority, and writing where it points keeps its claim true."""
    try:
        text = Path(sidecar).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(rf"^Vault projection at `{re.escape(ENTRY_HOME)}/([^`/]+)`", text, flags=re.MULTILINE)
    if match is None:
        return None
    name, suffix = match.group(1), f"-{uid}.md"
    if name == f"{uid}.md" or (name.endswith(suffix) and len(name) > len(suffix)):
        return name
    return None


def _entry_slug_source(meta: dict):
    return source_slug_title(meta.get("source_filename"))


def _mirror_slug_source(meta: dict):
    return meta.get("title") or meta.get("source_folder_name")


def _title(meta: dict) -> str:
    return meta["title"] or meta["source_filename"]


def _styles_block(meta: dict, helpers: RenderHelpers) -> str:
    return helpers.styles_yaml(meta["original_styles"]) + "\n" if meta["original_styles"] else ""


def _memberships(meta):
    parents = [meta["parent"]]
    if meta.get("work_project") and meta["work_project"] not in parents:
        parents.append(meta["work_project"])
    return parents


def _membership_lines(meta, quote):
    return "\n".join("  - " + quote(uid) for uid in _memberships(meta))


def _content_line(meta):
    return f"content_sha256: {meta['content_sha256']}\n" if meta.get("content_sha256") else ""


#: The optional version fields, in the order they render.
VERSION_KEYS = ("derived_from", "version_role", "milestone_label", "revision_state")


def _version_lines(meta, quote, *, sidecar=True):
    lines = ""
    if meta.get("derived_from"):
        lines += f"derived_from: {quote(meta['derived_from'])}\n"
    if meta.get("version_role"):
        lines += f"version_role: {_bare_or_quoted(meta['version_role'], quote)}\n"
    if meta.get("milestone_label"):
        lines += f"milestone_label: {quote(meta['milestone_label'])}\n"
    if meta.get("revision_state"):
        lines += f"revision_state: {_bare_or_quoted(meta['revision_state'], quote)}\n"
    return lines + _check_lines(meta, quote, sidecar=sidecar)


#: The check at filing (dev-spec f01588146fda): the per-source decision-check state (`unchecked`, `checked`,
#: `text-unreadable`) and the source's own date with its basis (`stated`, `inferred`, `unknown`, the last with a null
#: date). Set at filing through this writer, changed afterwards only through `patch_pair`, and kept by every re-render
#: that keeps the version keys. A pair filed before them, or into a project that names no decision list, has no
#: `decision_check`; a pair filed before them has no date either, which a reader takes as unknown.
#: `decision_check_version` is the content sha256 of the version whose check was closed, and
#: `decision_check_receipt` the source-scoped durable receipt of that close when the ordinary event could not carry it
#: (f0152774be54 AC9 as amended), kept as one JSON text on the source's own sidecar, under the source's own access.
#: `decision_check_exempt: charter` records that a filing which would have marked the source did not, because it is
#: the project's own charter (f015ea409aa1; Argus A228): without it a charter that later loses its line could not be
#: told from a file that was never due a check.
#: The receipt is SIDECAR_ONLY: the entry never renders it, so no index row carries it (the indexer reads entries,
#: never `.tropo-studio/` sidecars; second independent read F6).
CHECK_KEYS = ("decision_check", "source_date", "source_date_basis", "decision_check_version",
              "decision_check_receipt", "decision_check_exempt")
SIDECAR_ONLY = ("decision_check_receipt",)


def _check_lines(meta, quote, *, sidecar=True):
    """The check keys, each only when present, so every other pair renders the bytes it always did. A date is always
    written quoted (a calendar date stays a calendar date; YAML would retype it), and an unknown one as null. The
    entry (`sidecar=False`) never carries the SIDECAR_ONLY receipt."""
    lines = ""
    if meta.get("decision_check"):
        lines += f"decision_check: {_bare_or_quoted(meta['decision_check'], quote)}\n"
    if meta.get("decision_check_exempt"):
        lines += f"decision_check_exempt: {_bare_or_quoted(meta['decision_check_exempt'], quote)}\n"
    if meta.get("source_date_basis"):
        date = meta.get("source_date")
        lines += "source_date: " + (quote(str(date)) if date else "null") + "\n"
        lines += f"source_date_basis: {_bare_or_quoted(meta['source_date_basis'], quote)}\n"
    if meta.get("decision_check_version"):
        lines += f"decision_check_version: {quote(str(meta['decision_check_version']))}\n"
    if sidecar and meta.get("decision_check_receipt"):
        lines += f"decision_check_receipt: {quote(str(meta['decision_check_receipt']))}\n"
    return lines


def _audience_lines(meta, quote):
    """The audience fields a milestone's source sidecar declares, in the order it declared them (none: nothing, so an
    ordinary pair's sidecar is byte for byte what it was). A list is written one quoted item per line."""
    lines = ""
    for key, value in (meta.get("declared_audience") or {}).items():
        if isinstance(value, (list, tuple)) and value:
            lines += f"{key}:\n" + "".join(f"  - {quote(str(item))}\n" for item in value)
        elif isinstance(value, (list, tuple)):
            lines += f"{key}: []\n"
        else:
            lines += f"{key}: {_bare_or_quoted(value, quote)}\n"
    return lines


def render_sidecar(meta: dict, helpers: RenderHelpers) -> str:
    """The sidecar, `<folder>/.tropo-studio/<file>.tropo.md`: the authority for the record."""
    _refuse_unrenderable(meta)
    quote = helpers.quote
    title = _title(meta)
    body_title = title.replace("\n", " ").replace("`", "'")
    body_path = meta["sidecar_source_path"].replace("`", "'")
    content_class = helpers.content_class(
        meta["sidecar_source_path"], {"type": "external-artifact", "source_hash": meta["source_hash"]})
    entry_relpath = meta["entry_relpath"] or default_entry_relpath(meta["uid"])
    return f"""---
uid: {quote(meta['uid'])}
type: external-artifact
status: {meta['status']}
title: {quote(title)}
content_class: {content_class}
owner: {_bare_or_quoted(meta['owner'], quote)}
source_filename: {quote(meta['source_filename'])}
source_path: {quote(meta['sidecar_source_path'])}
original_path: {quote(meta['original_path'])}
source_size_bytes: {meta['source_size_bytes']}
source_mtime: {meta['source_mtime']}
source_hash: {meta['source_hash']}
hash_function: {meta['hash_function']}
{_content_line(meta)}{_version_lines(meta, quote)}{_audience_lines(meta, quote)}member_of:
{_membership_lines(meta, quote)}
governance: {meta['governance']}
description: {quote(meta['description'])}
{_tag_lines(meta, quote)}{_relation_lines(meta['relations'], quote)}{_styles_block(meta, helpers)}created: {meta['created']}
created_by: {_bare_or_quoted(meta['created_by'], quote)}
modified: {meta['modified']}
modified_by: {_bare_or_quoted(meta['modified_by'], quote)}
schema_version: {meta['schema_version']}
---

# {body_title} — Tropo Sidecar

Governs `{body_path}` in folder-project `{meta['parent']}`.
Vault projection at `{entry_relpath}` (Tier 1).
"""


def render_entry(meta: dict, helpers: RenderHelpers) -> str:
    """The entry, `vault/files/<uid>.md` or `<slug>-<uid>.md` (`entry_path`): derived from the sidecar, never edited
    by hand."""
    _refuse_unrenderable(meta)
    quote = helpers.quote
    title = _title(meta)
    classified = {
        "uid": meta["uid"], "type": "external-artifact", "status": meta["status"], "title": title,
        "owner": meta["owner"], "description": meta["description"], "created": meta["created"],
        "created_by": meta["created_by"], "modified": meta["modified"], "modified_by": meta["modified_by"],
        "schema_version": meta["schema_version"], "source_hash": meta["source_hash"],
    }
    content_class = helpers.content_class(meta["source_path"], classified)
    body_title = title.replace("`", "'").replace("\n", " ")
    mount_block = ""
    if meta["mount_uid"]:
        mount_block = f"mount_uid: {quote(meta['mount_uid'])}\n"
        if meta["mount_relpath"] is not None:
            mount_block += f"mount_relpath: {quote(meta['mount_relpath'])}\n"
    return f"""---
uid: {quote(meta['uid'])}
type: external-artifact
status: {meta['status']}
title: {quote(title)}
content_class: {content_class}
owner: {_bare_or_quoted(meta['owner'], quote)}
source_sidecar: {quote(meta['sidecar_ref'])}
source_filename: {quote(meta['source_filename'])}
source_path: {quote(meta['source_path'])}
original_path: {quote(meta['original_path'])}
source_size_bytes: {meta['source_size_bytes']}
source_mtime: {meta['source_mtime']}
source_hash: {meta['source_hash']}
hash_function: {meta['hash_function']}
{_content_line(meta)}{_version_lines(meta, quote, sidecar=False)}description: {quote(meta['description'])}
member_of:
{_membership_lines(meta, quote)}
governance: {meta['governance']}
{_tag_lines(meta, quote)}{_relation_lines(meta['relations'], quote) or _NO_RELATIONS}extraction_scope: {_bare_or_quoted(meta['scope'], quote)}
availability: available
projection_authority: derived-only
{mount_block}{_styles_block(meta, helpers)}created: {meta['created']}
created_by: {_bare_or_quoted(meta['created_by'], quote)}
modified: {meta['modified']}
modified_by: {_bare_or_quoted(meta['modified_by'], quote)}
schema_version: {meta['schema_version']}
---

# {body_title} (vault projection)

**Relations**

{_relations_body(meta['relations'])}

**Source:** [{meta['source_path']}]({helpers.link(meta['source_path'])})
**Sidecar:** [{meta['sidecar_ref']}]({helpers.link(meta['sidecar_ref'])})

*Strictly derived from the authoritative sidecar. Hand edits are replaced and
reported by `tropo-folder.py reconcile`.*
"""


def entry_index_row(meta: dict, helpers: RenderHelpers) -> dict:
    """The entry's row in the current index, from the same dict, in the key order the indexer emits."""
    row = {
        "uid": meta["uid"],
        "type": "external-artifact",
        "title": _title(meta),
        "description": meta["description"],
        "state": "active",
        "status": meta["status"],
        "owner": meta["owner"],
        "governance": meta["governance"],
        "source_filename": meta["source_filename"],
        "source_path": meta["source_path"],
        "original_path": meta["original_path"],
        "member_of": _memberships(meta),
        "created": meta["created"],
        "modified": meta["modified"],
        "created_by": meta["created_by"],
        "modified_by": meta["modified_by"],
        "schema_version": meta["schema_version"],
        "extraction_scope": meta["scope"],
        "availability": "available",
        "projection_authority": "derived-only",
        "file_ext": "md",
    }
    if meta.get("content_sha256"):
        for key in ("source_hash", "hash_function", "content_sha256", "source_size_bytes", "source_mtime"):
            row[key] = meta[key]
    for key in VERSION_KEYS:
        if meta.get(key):
            row[key] = meta[key]
    if meta.get("decision_check"):
        row["decision_check"] = meta["decision_check"]
    if meta.get("decision_check_exempt"):
        row["decision_check_exempt"] = meta["decision_check_exempt"]
    if meta.get("source_date_basis"):
        row["source_date"] = meta.get("source_date") or None
        row["source_date_basis"] = meta["source_date_basis"]
    if meta.get("decision_check_version"):  # the scoped receipt is SIDECAR_ONLY: never in an index row
        row["decision_check_version"] = meta["decision_check_version"]
    if meta["mount_uid"]:
        row["mount_uid"] = meta["mount_uid"]
        if meta["mount_relpath"] is not None:
            row["mount_relpath"] = meta["mount_relpath"]
    if meta["tags"]:
        row["tags"] = list(meta["tags"])
    if meta["relations"]:
        row["relations"] = [dict(relation) for relation in meta["relations"]]
    # Classified from the row's own fields, set last so the policy sees exactly what is written.
    row["content_class"] = helpers.content_class(meta["source_path"], row)
    return row


def index_entry(studio_root, meta: dict, helpers: RenderHelpers, route_row):
    """The entry's index row through the caller's sealed router.

    Returns the router's answer, or None when no row is due: a mounted record (the folder-mount tool indexes a mount's
    records itself, as one sealed batch after the walk), a Studio with no index yet (its first full rebuild derives
    the row), or a uid the index already has. An index that cannot be read does not block the pair.
    """
    if meta["mount_uid"]:
        return None
    index_path = Path(studio_root) / INDEX_RELPATH
    if not index_path.exists():
        return None
    try:
        with index_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    existing = json.loads(line)
                except ValueError:
                    continue
                if isinstance(existing, dict) and existing.get("uid") == meta["uid"]:
                    return None
    except OSError:
        return None
    return route_row(entry_index_row(meta, helpers))


def entry_path(studio_root, uid: str, title=None) -> Path:
    """Where the entry for `uid` is written: the file that carries the uid now, under any slug (resolved through
    governed_path, which reads each candidate's frontmatter and refuses two claimants), else a new name.

    The new name is `<uid>.md` for a reader (no `title`), as it always was. A writer passes the slug source as
    `title`, and a new entry is then named by `governed_path.mint_basename` (`<slug>-<uid>.md` with the switch on,
    `<uid>.md` with it off). An existing entry always wins, whatever the switch says now."""
    root = Path(studio_root)
    found = governed_path.resolve_governed_path(uid, root, home=ENTRY_HOME)
    if found is not None:
        return root / Path(found).relative_to(root.resolve())
    if title is None:
        return root / default_entry_relpath(uid)
    return root / ENTRY_HOME / governed_path.mint_basename(uid, title, root)


def _stage(final: Path, data: bytes) -> Path:
    """`data` in a new temporary file beside `final`, flushed to disk. Created as an ordinary write creates a file
    (0o666 less the umask), so the placed file has the mode it always had. Bytes, not text: no newline translation.

    The temporary name is this process's id and a count, made unique by O_EXCL; it is not an identifier, so it is not
    drawn from a random-hex call the mint chokepoint (tropo-validate's check_mint_id_chokepoint) rightly reads as one.
    """
    for _ in range(1000):
        tmp = final.parent / f".{final.name}.{os.getpid()}.{next(_STAGE_COUNT)}.tmp"
        try:
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError(f"no free temporary name beside {final}")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _discard([tmp])
        raise
    return tmp


def _place(tmp: Path, final: Path) -> None:
    """Rename a staged file into place (atomic on one filesystem)."""
    os.replace(str(tmp), str(final))


def _remove(path: Path) -> None:
    Path(path).unlink()


def _discard(paths) -> None:
    """Remove staged files that will not be placed. Best effort: a name that is already gone is fine."""
    for path in paths:
        try:
            Path(path).unlink()
        except OSError:
            pass


def _prior_bytes(path: Path):
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def _roll_back(sidecar_path: Path, prior, failure: BaseException) -> None:
    """Undo a placed sidecar whose entry could not be placed: remove it, or put its prior bytes back."""
    try:
        if prior is None:
            _remove(sidecar_path)
        else:
            _place(_stage(sidecar_path, prior), sidecar_path)
    except BaseException as rollback_failure:
        raise PairWriteError(
            f"half pair left: the sidecar {sidecar_path} was placed and its entry was not ({failure}); rolling the "
            f"sidecar back failed ({rollback_failure}). Cure: remove that sidecar, or re-render its entry from it."
        ) from failure


def write_pair(studio_root, sidecar_path, meta: dict, helpers: RenderHelpers, *, route_row=None,
               member_line=None) -> PairWrite:
    """Write one governed pair: the sidecar and the entry from `meta`, placed as a pair, then the entry's index row
    (through `route_row`, the caller's sealed router) and the folder's member line (`member_line`, the caller's).

    Both files are rendered and staged before either is placed; the sidecar is placed first; a failure placing the
    entry rolls the sidecar back and is raised as it came. A failure in the index step or the member line is raised
    with the pair whole.
    """
    studio_root = Path(studio_root)
    sidecar_path = Path(sidecar_path)
    entry = entry_path(studio_root, meta["uid"], title=_entry_slug_source(meta))
    meta = dict(meta, entry_relpath=entry.relative_to(studio_root).as_posix())
    sidecar_bytes = render_sidecar(meta, helpers).encode("utf-8")
    entry_bytes = render_entry(meta, helpers).encode("utf-8")
    sidecar_path.parent.mkdir(parents=True, exist_ok=True)
    entry.parent.mkdir(parents=True, exist_ok=True)

    staged = []
    try:
        staged.append(_stage(sidecar_path, sidecar_bytes))
        staged.append(_stage(entry, entry_bytes))
    except BaseException:
        _discard(staged)
        raise
    sidecar_tmp, entry_tmp = staged
    prior = _prior_bytes(sidecar_path)
    try:
        _place(sidecar_tmp, sidecar_path)
    except BaseException:
        _discard(staged)
        raise
    try:
        _place(entry_tmp, entry)
    except BaseException as failure:
        _discard([entry_tmp])
        _roll_back(sidecar_path, prior, failure)
        raise

    indexed = None
    if route_row is not None:
        indexed = index_entry(studio_root, meta, helpers, route_row)
    if member_line is not None:
        member_line()
    return PairWrite(meta["uid"], sidecar_path, entry, indexed)


# --------------------------------------------------------------------------- #
# The folder record (phase 3, Talos T110's ruling 2): the marker and its mirror #
# --------------------------------------------------------------------------- #

#: The one folder dict. `folder_class` is the manifest's `class` (renamed here only because `class` is a keyword).
FOLDER_KEYS = (
    "uid", "title", "owner", "description", "folder_class", "tags", "relations", "scope", "parent",
    "source_folder_name", "original_path", "marker_ref", "governance", "status",
    "created", "created_by", "modified", "modified_by", "schema_version",
    "fields",  # AC10 (phase 7): a Studio's declared folder fields, {name: value}; none renders nothing
)
#: The pair's own defaults, for the keys a folder shares with it (one place for each default).
_FOLDER_DEFAULTS = {key: _DEFAULTS[key]
                    for key in ("description", "tags", "relations", "governance", "status", "schema_version")}

#: A folder's marker, inside the folder's own .tropo-studio/.
MARKER_NAME = ".tropo-folder.md"

#: What write_folder wrote; `indexed` as in PairWrite.
FolderWrite = namedtuple("FolderWrite", ("uid", "marker_path", "mirror_path", "indexed"))

#: The Members section of a mirror: the pattern the walker's rebuild_folder_mirror replaces, so either rebuild finds
#: what the other wrote.
_MEMBERS = re.compile(r"\n## Members\n.*?(?=\n##|\n\*Mirror authored|\Z)", re.DOTALL)
_MIRROR_FOOTER = "*Mirror authored by"
#: The mirror's closing paragraph, ONE text for both renderers (this module's and the walker's `render_folder_mirror`, which reconcile compares a mirror
#: with). It names no record: it used to start with a link to a spec record that only the tool's own Studio holds, a dead link in every other Studio's
#: index (A213 1630, 2774). The phrase is KEPT, word for word: tropo-folder.py recognises a folder mirror by it (`_is_verified_mount_projection`), so a mirror
#: written without it would not be known as one.
MIRROR_UID_PARAGRAPH = "folder-mirror UID-duplication sanctioned exception."


def folder_metadata(**values) -> dict:
    """The one folder dict the marker, the mirror and the mirror's index row are rendered from."""
    unknown = sorted(set(values) - set(FOLDER_KEYS))
    if unknown:
        raise TypeError(f"folder_metadata() got unknown key(s) {unknown}; the folder's keys are {list(FOLDER_KEYS)}")
    if not values.get("uid"):
        raise TypeError("folder_metadata() needs the folder's uid")
    meta = {key: values.get(key, _FOLDER_DEFAULTS.get(key)) for key in FOLDER_KEYS}
    _listed(meta, "tags", "relations")
    return meta


def _folder_lines(meta: dict, quote) -> str:
    """class, tags and relationships, each written only when present: a folder without them is the walker's bytes."""
    lines = f"class: {quote(meta['folder_class'])}\n" if meta["folder_class"] else ""
    return (lines + _tag_lines(meta, quote) + _relation_lines(meta["relations"], quote, key="relationships")
            + _field_lines(meta, quote))


def _field_lines(meta: dict, quote) -> str:
    """AC10: the Studio's declared folder fields the folder carries, one `name: value` line each in name order; a
    field name the caller did not check, or a value that is not text, is refused rather than written."""
    fields = meta.get("fields") or {}
    if not isinstance(fields, dict):
        raise ValueError(f"the folder writer cannot render fields {fields!r}: a mapping of name to text")
    lines = []
    for name in sorted(fields):
        if not (isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name)):
            raise ValueError(f"the folder writer cannot render the field name {name!r}")
        if not (isinstance(fields[name], str) and fields[name]):
            raise ValueError(f"the folder writer cannot render {name}: {fields[name]!r}: a field's value is text")
        lines.append(f"{name}: {quote(fields[name])}\n")
    return "".join(lines)


def _folder_body_name(meta: dict) -> str:
    return meta["source_folder_name"].replace("`", "'").replace("\n", " ")


def render_marker(meta: dict, helpers: RenderHelpers) -> str:
    """The folder's marker, `<folder>/.tropo-studio/.tropo-folder.md`: the authority for the folder record. The
    walker's write_folder_marker template, with the values the dict carries."""
    _refuse_unrenderable(meta, edges="relationships")
    quote = helpers.quote
    return f"""---
uid: {quote(meta['uid'])}
type: project
status: {meta['status']}
title: {quote(meta['title'])}
description: {quote(meta['description'])}
owner: {_bare_or_quoted(meta['owner'], quote)}
state: active
lifecycle: standing
source_folder_name: {quote(meta['source_folder_name'])}
original_path: {quote(meta['original_path'])}
governance: {meta['governance']}
member_of:
  - {quote(meta['parent'])}
{_folder_lines(meta, quote)}created: {meta['created']}
created_by: {_bare_or_quoted(meta['created_by'], quote)}
modified: {meta['modified']}
modified_by: {_bare_or_quoted(meta['modified_by'], quote)}
schema_version: {meta['schema_version']}
---

# {_folder_body_name(meta)} — Tropo Folder Marker

This folder is governed by Tropo. Files inside are members of this folder-project.
Sidecars live in `.tropo-studio/` alongside this marker.
"""


def render_mirror(meta: dict, helpers: RenderHelpers, members_section: str) -> str:
    """The folder's vault mirror (derived from the marker): the walker's mirror template, with the dict's values, the
    scope the mirror's index row carries, and the Members section the caller built (the walker's
    _build_mirror_members_section, the one home of the member line)."""
    _refuse_unrenderable(meta, edges="relationships")
    quote = helpers.quote
    return f"""---
uid: {quote(meta['uid'])}
type: project
status: {meta['status']}
title: {quote(meta['title'])}
description: {quote(meta['description'])}
owner: {_bare_or_quoted(meta['owner'], quote)}
state: active
lifecycle: standing
source_folder_name: {quote(meta['source_folder_name'])}
original_path: {quote(meta['original_path'])}
governance: {meta['governance']}
mirror_of: {meta['uid']}
folder_marker_path: {quote(meta['marker_ref'])}
availability: available
projection_authority: derived-only
extraction_scope: {_bare_or_quoted(meta['scope'], quote)}
member_of:
  - {quote(meta['parent'])}
{_folder_lines(meta, quote)}created: {meta['created']}
created_by: {_bare_or_quoted(meta['created_by'], quote)}
modified: {meta['modified']}
modified_by: {_bare_or_quoted(meta['modified_by'], quote)}
schema_version: {meta['schema_version']}
---

# {_folder_body_name(meta)} — Tropo Folder (vault mirror)

This entry is the vault-resident MIRROR of the on-disk folder-marker at
`{_body_text(meta['marker_ref'])}`. The two files share the same UID and represent
a single governed entity with two on-disk representations:

- On-disk marker (portable; travels with the folder if moved)
- Vault mirror (this file; queryable via the vault index + tropo-nav)

{MIRROR_UID_PARAGRAPH}

{members_section}
{_MIRROR_FOOTER} `{_body_text(meta['created_by'])}`. Strictly derived; hand edits
are replaced and reported by `tropo-folder.py reconcile`.*
"""


def folder_index_row(meta: dict) -> dict:
    """The mirror's row in the current index, from the same dict, in the walker's mirror-row key order."""
    row = {
        "uid": meta["uid"], "type": "project", "title": meta["title"], "description": meta["description"],
        "state": "active", "status": meta["status"], "stage": "build", "owner": meta["owner"],
        "lifecycle": "standing", "governance": meta["governance"], "source_folder_name": meta["source_folder_name"],
        "original_path": meta["original_path"], "mirror_of": meta["uid"], "folder_marker_path": meta["marker_ref"],
        "member_of": [meta["parent"]], "created": meta["created"], "modified": meta["modified"],
        "created_by": meta["created_by"], "modified_by": meta["modified_by"],
        "schema_version": meta["schema_version"], "extraction_scope": meta["scope"], "availability": "available",
        "projection_authority": "derived-only",
    }
    if meta["folder_class"]:
        row["class"] = meta["folder_class"]
    if meta["tags"]:
        row["tags"] = list(meta["tags"])
    if meta["relations"]:
        row["relationships"] = [dict(relation) for relation in meta["relations"]]
    row["file_ext"] = "md"
    return row


def _uid_indexed(studio_root, uid: str):
    """True when the current index already has `uid`, False when it has not, None when there is no index to read
    (as index_entry reads it: a row that cannot be parsed is skipped)."""
    surface = Path(studio_root) / INDEX_RELPATH
    if not surface.is_file():
        return None
    try:
        with surface.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    existing = json.loads(line)
                except ValueError:
                    continue
                if isinstance(existing, dict) and existing.get("uid") == uid:
                    return True
    except OSError:
        return None
    return False


def _roll_back_marker(marker_path: Path, prior, failure: BaseException) -> None:
    try:
        if prior is None:
            _remove(marker_path)
        else:
            _place(_stage(marker_path, prior), marker_path)
    except BaseException as rollback_failure:
        raise PairWriteError(
            f"half folder record left: the marker {marker_path} was placed and its mirror was not ({failure}); rolling "
            f"the marker back failed ({rollback_failure}). Cure: remove that marker, or re-render its mirror from it."
        ) from failure


def write_folder(studio_root, folder_path, meta: dict, helpers: RenderHelpers, *, members_section: str,
                 route_row=None) -> FolderWrite:
    """Write one folder record: the marker and the mirror from `meta`, placed as a pair (the marker first, rolled back
    if the mirror cannot be placed), then the mirror's index row through `route_row` when the index has no row for
    the uid yet. A failure in the index step is raised with the record whole."""
    studio_root = Path(studio_root)
    marker = Path(folder_path) / ".tropo-studio" / MARKER_NAME
    mirror = entry_path(studio_root, meta["uid"], title=_mirror_slug_source(meta))
    marker_bytes = render_marker(meta, helpers).encode("utf-8")
    mirror_bytes = render_mirror(meta, helpers, members_section).encode("utf-8")
    marker.parent.mkdir(parents=True, exist_ok=True)
    mirror.parent.mkdir(parents=True, exist_ok=True)

    staged = []
    try:
        staged.append(_stage(marker, marker_bytes))
        staged.append(_stage(mirror, mirror_bytes))
    except BaseException:
        _discard(staged)
        raise
    marker_tmp, mirror_tmp = staged
    prior = _prior_bytes(marker)
    try:
        _place(marker_tmp, marker)
    except BaseException:
        _discard(staged)
        raise
    try:
        _place(mirror_tmp, mirror)
    except BaseException as failure:
        _discard([mirror_tmp])
        _roll_back_marker(marker, prior, failure)
        raise

    indexed = None
    if route_row is not None and _uid_indexed(studio_root, meta["uid"]) is False:
        indexed = route_row(folder_index_row(meta))
    return FolderWrite(meta["uid"], marker, mirror, indexed)


def supersede_entry(studio_root, uid: str, superseded_by: str, *, modified, modified_by,
                    helpers: RenderHelpers) -> bool:
    """Archive the entry of `uid` (importer v2, AC14's replace on a current identity, taken with
    --confirm-replace-current): its status becomes `superseded`, `superseded_by` names the uid that replaces it, and
    the editor is stamped; it is never deleted. The caller's targeted refresh then moves its row to the archive
    surface (the indexer's archive predicate). False when it already says so (a resumed run); a frontmatter without
    exactly one status, modified and modified_by line is refused rather than guessed at."""
    path = entry_path(studio_root, uid)
    text = path.read_bytes().decode("utf-8")
    end = text.find("\n---\n", 4)
    if not text.startswith("---\n") or end < 0:
        raise ValueError(f"{path} has no frontmatter to archive")
    head, body = text[:end + 1], text[end + 1:]
    successor = _bare_or_quoted(superseded_by, helpers.quote)
    for key in ("status", "modified", "modified_by"):
        count = len(re.findall(rf"^{key}: .*$", head, flags=re.MULTILINE))
        if count != 1:
            raise ValueError(f"{path} carries {count} `{key}:` lines in its frontmatter, not one; not archived")
    if (re.search(r"^status: superseded$", head, flags=re.MULTILINE)
            and re.search(rf"^superseded_by: {re.escape(successor)}$", head, flags=re.MULTILINE)):
        return False
    head = re.sub(r"^superseded_by: .*\n", "", head, flags=re.MULTILINE)
    head = re.sub(r"^status: .*$", lambda _match: f"status: superseded\nsuperseded_by: {successor}", head, count=1,
                  flags=re.MULTILINE)
    head = re.sub(r"^modified: .*$", lambda _match: f"modified: {modified}", head, count=1, flags=re.MULTILINE)
    head = re.sub(r"^modified_by: .*$", lambda _match: f"modified_by: {_bare_or_quoted(modified_by, helpers.quote)}",
                  head, count=1, flags=re.MULTILINE)
    _place(_stage(path, (head + body).encode("utf-8")), path)
    return True


def rebuild_members(studio_root, uid: str, members_section: str, *, modified, modified_by,
                    helpers: RenderHelpers) -> bool:
    """Put `members_section` in the mirror of folder `uid` (the member line), and stamp `modified` and `modified_by`,
    only when the section changes; an unchanged section writes no byte. False when there is no mirror to rebuild."""
    mirror = entry_path(studio_root, uid)
    if not mirror.is_file():
        return False
    text = mirror.read_bytes().decode("utf-8")
    replacement = "\n" + members_section.lstrip("\n").rstrip() + "\n"
    if _MEMBERS.search(text):
        new = _MEMBERS.sub(lambda _match: replacement, text, count=1)
    elif _MIRROR_FOOTER in text:
        new = text.replace(_MIRROR_FOOTER, members_section.rstrip() + "\n\n" + _MIRROR_FOOTER, 1)
    else:
        new = text + "\n" + members_section
    if new == text:
        return False
    stamp = _bare_or_quoted(modified_by, helpers.quote)
    new = re.sub(r"^modified: .*$", lambda _match: f"modified: {modified}", new, count=1, flags=re.MULTILINE)
    new = re.sub(r"^modified_by: .*$", lambda _match: f"modified_by: {stamp}", new, count=1, flags=re.MULTILINE)
    _place(_stage(mirror, new.encode("utf-8")), mirror)
    return True
