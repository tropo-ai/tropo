"""Version-1, read-only local export reach and explicit packet/CLI selection.

Explicit manifests support UTF-8 text/Markdown, HTML text exports and
DOCX/PPTX/XLSX OOXML text runs. This is not a native vendor export parser. HTML
entities are decoded, block tags introduce newlines, script/style/head are
excluded. Office text uses tropo-extract-text's stdlib _ooxml function (no
Spotlight/cloud hydration); XLSX therefore requires sharedStrings.xml, and XML entities retain the extractor's spelling. Locators
and character offsets address this named extracted-text domain, not XML bytes.

No source is configured by default. Roots must be outside the canonical Vault and any
additional canonical import homes supplied by the caller. Studio scratch exports
are permitted when they do not overlap those protected homes. A trusted resolver
must return export access for this exact principal/source/corpus on EVERY call;
its context label is never itself authorization. Resolvers are local bounded
callbacks, not provider clients. Static export ACLs never certify live SaaS ACLs.
Results are unranked candidates in manifest path/span order for the shared
orient ranker; this adapter defines no relevance score or alternate ranker.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import hashlib
from html.parser import HTMLParser
import importlib.util
import io
import json
import math
import os
import re
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import time
from typing import Callable
from urllib.parse import urlsplit
import zipfile
import xml.etree.ElementTree as ET

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.distiller_content import chunk_body
from lib.distiller_query import InMemoryQueryIndex, normalize_query_terms

FORMATS = frozenset({'.txt', '.md', '.html', '.htm', '.docx', '.pptx', '.xlsx'})
EXTRACTION_VERSION = 'local-export-text-v1'


@dataclass(frozen=True)
class ExportDocument:
    path: str
    corpus_id: str
    document_id: str | None = None
    original_locator: str | None = None


@dataclass(frozen=True)
class ExportPermission:
    principal: str
    source_id: str
    corpus_id: str
    context: str
    allowed_paths: tuple[str, ...]
    allowed: bool = True


@dataclass(frozen=True)
class ReachRequest:
    request_id: str
    query: str
    source_id: str
    corpus_id: str
    principal: str
    version: int = 1
    max_results: int = 8
    max_bytes: int = 4 * 1024 * 1024
    timeout_seconds: float = 10
    require_live_acl: bool = False


@dataclass(frozen=True)
class LocalExportConfig:
    source_id: str
    export_root: Path
    studio_root: Path
    documents: tuple[ExportDocument, ...]
    permission_resolver: Callable[[ReachRequest], ExportPermission | None] | None = None
    protected_roots: tuple[Path, ...] = ()
    max_bytes: int = 4 * 1024 * 1024
    max_results: int = 32
    timeout_seconds: float = 10
    max_chunk_bytes: int = 8192


class _ReachFailure(Exception):
    pass


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _relative(value: str) -> tuple[str, ...]:
    if not isinstance(value, str) or not value or '\\' in value or '\x00' in value:
        raise _ReachFailure('malformed_locator')
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in {'', '.', '..'} for p in value.split('/')):
        raise _ReachFailure('malformed_locator')
    return path.parts


def _locator(value: str | None) -> None:
    if value is None:
        return
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        raise _ReachFailure('malformed_locator')
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {'https', 'http'} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
        _ = parsed.port
    except ValueError:
        raise _ReachFailure('malformed_locator') from None


def _read(root: Path, relative: str, limit: int) -> bytes:
    """Descriptor-relative traversal rejects symlinks, devices and placeholders."""
    parts = _relative(relative)
    fd = None
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        preliminary = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if getattr(preliminary, 'st_flags', 0) & 0x40000000:
            raise _ReachFailure('dataless')
        leaf = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(leaf, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise _ReachFailure('unsupported_layout')
            if getattr(before, 'st_flags', 0) & 0x40000000:
                raise _ReachFailure('dataless')
            if not before.st_mode & 0o444:
                raise _ReachFailure('unreadable')
            if before.st_size > limit:
                raise _ReachFailure('byte_limit')
            raw = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
            if len(raw) > limit:
                raise _ReachFailure('byte_limit')
            if (before.st_mtime_ns, before.st_ctime_ns, before.st_size) != (after.st_mtime_ns, after.st_ctime_ns, after.st_size):
                raise _ReachFailure('stale_extraction')
            return raw
    except PermissionError:
        raise _ReachFailure('unreadable') from None
    except FileNotFoundError:
        raise _ReachFailure('missing_file') from None
    except OSError as exc:
        raise _ReachFailure('malformed_locator' if exc.errno in {errno.ELOOP, errno.ENOTDIR} else 'unreadable') from None
    finally:
        if fd is not None:
            os.close(fd)


class _VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in {'script', 'style', 'head'}:
            self.hidden.append(tag)
        if not self.hidden and tag in {'p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'tr'}:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif not self.hidden and tag in {'p', 'div', 'li', 'h1', 'h2', 'h3', 'tr'}:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _extract_bytes(raw: bytes, suffix: str, limit: int) -> str:
    if suffix in {'.txt', '.md'}:
        return raw.decode('utf-8-sig')
    if suffix in {'.html', '.htm'}:
        parser = _VisibleHTML()
        parser.feed(raw.decode('utf-8-sig'))
        parser.close()
        return ''.join(parser.parts).strip()
    # Reuse the existing extractor over the immutable snapshot; no filesystem
    # cache, mdimport subprocess, network-capable library or import walker.
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        required = {'.docx': 'word/document.xml', '.xlsx': 'xl/sharedStrings.xml'}
        if suffix in required and required[suffix] not in names:
            raise _ReachFailure('unsupported_layout')
        parts = ([required[suffix]] if suffix in required else
                 sorted(n for n in names if re.fullmatch(r'ppt/slides/slide[0-9]+\.xml', n)))
        if not parts or len(names) != len(set(names)):
            raise _ReachFailure('unsupported_layout')
        if sum(p.file_size for p in archive.infolist()) > limit:
            raise _ReachFailure('byte_limit')
        # _ooxml intentionally swallows failed ZIP reads and malformed text.
        # Validate integrity and the selected XML parts first, so an extraction
        # failure cannot be certified as a successful empty search. This checks
        # inputs only; the existing extractor still supplies every text run.
        if archive.testzip() is not None:
            raise _ReachFailure('extraction_error')
        for part in parts:
            ET.fromstring(archive.read(part))
    spec = importlib.util.spec_from_file_location('reach_text_extractor', Path(__file__).parents[1] / 'tropo-extract-text.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    snapshot = io.BytesIO(raw)
    snapshot.suffix = suffix
    return module._ooxml(snapshot)


def _extract(raw: bytes, suffix: str, limit: int, timeout: float) -> str:
    try:
        process = subprocess.run(
            [sys.executable, '-B', str(Path(__file__).resolve()), '--extract', suffix, str(limit)],
            input=raw, capture_output=True, timeout=max(0.001, timeout),
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
        )
    except subprocess.TimeoutExpired:
        raise _ReachFailure('timeout') from None
    if process.returncode:
        raise _ReachFailure('extraction_error')
    value = json.loads(process.stdout)
    if value['status'] != 'ok':
        raise _ReachFailure(value['status'])
    return value['text']


class LocalExportReachAdapter:
    def __init__(self, config: LocalExportConfig | None = None):
        self.config = config

    def retrieve(self, request: ReachRequest) -> dict:
        """Return a JSON-serializable result, with no source/index/cache writes.

        Status ok/no_hits only means every authorized configured file was read.
        partial carries per-file diagnostics; result_limit reports continuation
        by stable chunk identity (call again with a larger explicit limit).
        """
        result = dict(version=1, request_id=getattr(request, 'request_id', None),
                      source_id=getattr(request, 'source_id', None),
                      retrieved_at=datetime.now(timezone.utc).isoformat(),
                      permission_context=None, live_source_acl_freshness='unverified',
                      status='invalid_request', hits=[], diagnostics=[], complete=False,
                      ranking='unranked_manifest_order', extraction_version=EXTRACTION_VERSION)
        config = self.config
        if not isinstance(request, ReachRequest) or request.version != 1 or not all(
            isinstance(v, str) and v.strip() for v in (request.request_id, request.query, request.source_id, request.corpus_id, request.principal)
        ) or not normalize_query_terms(request.query):
            return result
        if config is None:
            result['status'] = 'unconfigured'
            return result
        try:
            for value in (request.max_bytes, request.max_results, config.max_bytes, config.max_results, config.max_chunk_bytes):
                if type(value) is not int or value <= 0:
                    raise _ReachFailure('invalid_limits')
            for value in (request.timeout_seconds, config.timeout_seconds):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                    raise _ReachFailure('invalid_limits')
            deadline = time.monotonic() + min(request.timeout_seconds, config.timeout_seconds)
            if request.source_id != config.source_id:
                raise _ReachFailure('source_not_configured')
            root = Path(config.export_root).resolve()
            protected = ((Path(config.studio_root) / 'vault').resolve(),) + tuple(Path(p).resolve() for p in config.protected_roots)
            if any(root.is_relative_to(p) or p.is_relative_to(root) for p in protected):
                raise _ReachFailure('invalid_export_root')
            docs = sorted((d for d in config.documents if d.corpus_id == request.corpus_id), key=lambda d: d.path)
            if not docs:
                raise _ReachFailure('corpus_not_configured')
            if len({d.path for d in docs}) != len(docs):
                raise _ReachFailure('ambiguous_manifest')
            if len({d.document_id or f'{config.source_id}:{d.path}' for d in docs}) != len(docs):
                raise _ReachFailure('ambiguous_manifest')
            grant = self._permission(request)
            result['permission_context'] = grant.context
            if not any(d.path in grant.allowed_paths for d in docs):
                raise _ReachFailure('permission_denied')
            if request.require_live_acl:
                raise _ReachFailure('acl_freshness_unavailable')
            budget = min(request.max_bytes, config.max_bytes)
            hits, snapshots = [], {}
            terms = normalize_query_terms(request.query)
            for doc in docs:
                # Never read or disclose a document excluded by this principal.
                if doc.path not in grant.allowed_paths:
                    continue
                try:
                    if time.monotonic() >= deadline:
                        raise _ReachFailure('timeout')
                    _relative(doc.path)
                    _locator(doc.original_locator)
                    suffix = PurePosixPath(doc.path).suffix.lower()
                    if suffix not in FORMATS:
                        raise _ReachFailure('unsupported_format')
                    raw = _read(root, doc.path, budget)
                    budget -= len(raw)
                    text = _extract(raw, suffix, min(request.max_bytes, config.max_bytes), deadline - time.monotonic())
                    if time.monotonic() >= deadline:
                        raise _ReachFailure('timeout')
                    content_hash = _digest(raw)
                    body_hash = _digest(text.encode('utf-8'))
                    identity = doc.document_id or f'{config.source_id}:{doc.path}'
                    snapshots[doc.path] = content_hash
                    index = InMemoryQueryIndex({identity: text}, index_as_of=content_hash)
                    if not index.search_uids(terms):
                        continue
                    offset = 0
                    for span in chunk_body(identity, text, max_chunk_bytes=config.max_chunk_bytes):
                        start = text.find(span.text, offset)
                        end = start + len(span.text)
                        offset = end
                        if not InMemoryQueryIndex({identity: span.text}, index_as_of=content_hash).search_uids(terms):
                            continue
                        if len(span.text.encode('utf-8')) > config.max_chunk_bytes:
                            raise _ReachFailure('span_limit')
                        anchor = span.span_anchor.canonical()
                        key = [config.source_id, identity, doc.path, content_hash, body_hash, EXTRACTION_VERSION, start, end, anchor]
                        hits.append(dict(chunk_id=_digest(json.dumps(key, ensure_ascii=False).encode()),
                            delivery_tier='external', source_kind='local_export', external_document_id=identity,
                            source_id=config.source_id, corpus_id=doc.corpus_id, content_hash=content_hash,
                            revision=content_hash, body_hash=body_hash, source_format=suffix[1:],
                            locator=doc.original_locator or (root / doc.path).as_uri(), export_path=doc.path,
                            text=span.text, span=dict(start=start, end=end, anchor=anchor, domain=EXTRACTION_VERSION),
                            context=dict(before=text[max(0, start-160):start], after=text[end:end+160])))
                except _ReachFailure as exc:
                    hits = [h for h in hits if h['export_path'] != doc.path]
                    result['diagnostics'].append(dict(path=doc.path, status=str(exc)))
            # Permission and current bytes are checked again immediately before
            # delivery. A changed context cannot release already extracted text.
            if self._permission(request) != grant:
                raise _ReachFailure('permission_changed')
            for path, digest in snapshots.items():
                try:
                    if time.monotonic() >= deadline:
                        raise _ReachFailure('timeout')
                    if _digest(_read(root, path, min(request.max_bytes, config.max_bytes))) != digest:
                        raise _ReachFailure('stale_extraction')
                except _ReachFailure as exc:
                    hits = [h for h in hits if h['export_path'] != path]
                    result['diagnostics'].append(dict(path=path, status=str(exc)))
            limit = min(request.max_results, config.max_results)
            result['matched_chunks'] = len(hits)
            result['hits'] = hits[:limit]
            result['complete'] = not result['diagnostics'] and len(hits) <= limit
            result['status'] = ('partial' if result['diagnostics'] else 'result_limit' if len(hits) > limit else 'ok' if hits else 'no_hits')
            if len(hits) > limit:
                result['continuation'] = {'remaining_chunk_ids': [h['chunk_id'] for h in hits[limit:]], 'method': 'increase_explicit_result_limit'}
        except _ReachFailure as exc:
            result['status'] = str(exc)
            result['hits'] = []
            result['diagnostics'] = []
            result['permission_context'] = None
        return result

    def _permission(self, request: ReachRequest) -> ExportPermission:
        resolver = self.config.permission_resolver
        if resolver is None:
            raise _ReachFailure('permission_unavailable')
        try:
            grant = resolver(request)
        except Exception:
            raise _ReachFailure('permission_unavailable') from None
        if not isinstance(grant, ExportPermission) or (
            grant.principal, grant.source_id, grant.corpus_id
        ) != (request.principal, request.source_id, request.corpus_id) or not grant.context:
            raise _ReachFailure('permission_ambiguous')
        if grant.allowed is not True:
            raise _ReachFailure('permission_denied')
        if not isinstance(grant.allowed_paths, tuple) or any(not isinstance(p, str) for p in grant.allowed_paths):
            raise _ReachFailure('permission_ambiguous')
        return grant


INSTALLED_CONFIG = Path('.tropo-studio/orient-reach.json')
CONFIG_VERSION = 1
MAX_CONFIG_BYTES = 1024 * 1024


def _installed_bytes(path):
    with path.open('rb') as stream:
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        raise ValueError('reach configuration exceeds its byte bound')
    return raw



def _adopted_import_roots(studio_root):
    """Reuse the installed folder-mount reader; never maintain a parallel registry."""
    module_name = '_orient_reach_folder_mounts'
    try:
        module = sys.modules.get(module_name)
        if module is None:
            spec = importlib.util.spec_from_file_location(
                module_name, Path(__file__).resolve().parents[1] / 'tropo-folder.py')
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            try:
                spec.loader.exec_module(module)
            except Exception:
                sys.modules.pop(module_name, None)
                raise
        roots = []
        for mount in module.mounts(studio_root):
            if mount.state != module.STATE_ADOPTED:
                continue
            if not mount.path or not Path(mount.path).is_absolute():
                raise ValueError('adopted import root is unresolved')
            roots.append(Path(mount.path).resolve())
        return tuple(sorted(set(roots)))
    except Exception as error:
        raise ValueError('installed canonical import homes are unavailable') from error


def load_installed_adapter(studio_root, source_id):
    """Load only the Studio's installed local-source authority, never request grants.

    Installed adopted folder roots are discovered through tropo-folder.mounts;
    protected_roots can add exclusions but cannot remove installed import homes.
    The Vault is always protected by LocalExportReachAdapter. Grants are exact
    principal/source/corpus tuples, with explicit permitted document paths.
    Re-reading the pinned bytes on each permission check detects configuration
    revocation/change before any source read and immediately before delivery.
    """
    root = Path(studio_root).resolve()
    path = root / INSTALLED_CONFIG
    raw = _installed_bytes(path)

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate reach configuration key')
            result[key] = value
        return result

    installed = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(installed, dict) or type(installed.get('version')) is not int or installed['version'] != CONFIG_VERSION:
        raise ValueError('unsupported reach configuration version')
    if set(installed) != {'version', 'sources', 'protected_roots'}:
        raise ValueError('reach configuration requires sources and canonical import protected_roots')
    sources, protected = installed['sources'], installed['protected_roots']
    if not isinstance(sources, list) or len(sources) > 32 or not isinstance(protected, list):
        raise ValueError('invalid reach configuration collections')
    if any(not isinstance(p, str) or not Path(p).is_absolute() for p in protected):
        raise ValueError('canonical import homes must be absolute paths')
    if any(not isinstance(s, dict) or not isinstance(s.get('source_id'), str) or not s['source_id'] for s in sources):
        raise ValueError('invalid configured source')
    if len({s['source_id'] for s in sources}) != len(sources):
        raise ValueError('ambiguous configured source')
    source = next((s for s in sources if s['source_id'] == source_id), None)
    if source is None:
        return None
    if set(source) - {'source_id', 'export_root', 'documents', 'permissions', 'limits'}:
        raise ValueError('unknown configured source field')
    if not isinstance(source.get('export_root'), str) or not Path(source['export_root']).is_absolute():
        raise ValueError('approved export root must be absolute')
    documents, permissions = source.get('documents'), source.get('permissions')
    if not isinstance(documents, list) or len(documents) > 256 or not isinstance(permissions, list):
        raise ValueError('invalid document mapping or permissions')
    docs = tuple(ExportDocument(**d) for d in documents)
    if any(not isinstance(d.corpus_id, str) or not d.corpus_id or
           (d.document_id is not None and (not isinstance(d.document_id, str) or not d.document_id))
           for d in docs):
        raise ValueError('document corpus/identity is invalid')
    try:
        for document in docs:
            _relative(document.path)
            _locator(document.original_locator)
    except _ReachFailure:
        raise ValueError('document mapping is malformed') from None
    grants = {}
    for grant in permissions:
        if not isinstance(grant, dict) or set(grant) != {'principal', 'corpus_id', 'context', 'allowed_paths'}:
            raise ValueError('invalid export permission')
        if any(not isinstance(grant[k], str) or not grant[k] for k in ('principal', 'corpus_id', 'context')):
            raise ValueError('permission identity/context is required')
        paths = grant['allowed_paths']
        if not isinstance(paths, list) or any(not isinstance(p, str) for p in paths):
            raise ValueError('explicit permitted document paths are required')
        key = (grant['principal'], grant['corpus_id'])
        if key in grants:
            raise ValueError('ambiguous export permission')
        declared = {d.path for d in docs if d.corpus_id == grant['corpus_id']}
        if not set(paths).issubset(declared):
            raise ValueError('permission names an undeclared document')
        grants[key] = ExportPermission(grant['principal'], source_id, grant['corpus_id'],
                                      grant['context'], tuple(paths))
    limits = source.get('limits', {})
    if not isinstance(limits, dict) or set(limits) - {'max_bytes', 'max_results', 'timeout_seconds', 'max_chunk_bytes'}:
        raise ValueError('invalid configured limits')

    adopted_roots = _adopted_import_roots(root)

    def permission(request):
        if _adopted_import_roots(root) != adopted_roots:
            raise ValueError('installed canonical import homes changed')
        if _installed_bytes(path) != raw:
            raise ValueError('installed permission configuration changed')
        return grants.get((request.principal, request.corpus_id),
            ExportPermission(request.principal, source_id, request.corpus_id,
                             'static-export:not-authorized', (), allowed=False))

    return LocalExportReachAdapter(LocalExportConfig(source_id, Path(source['export_root']), root,
        docs, permission, tuple(Path(p) for p in protected) + adopted_roots, **limits))


def retrieve_installed(studio_root, *, source_id=None, corpus_id=None, principal, query, request_id):
    """Bounded, explicit consumer selection; no config/export reads by default."""
    report = dict(status='not_requested', selection=None, results=[], candidate_count=0,
                  ranking='unranked_external', hosted_source='unconfigured')
    if source_id is None and corpus_id is None:
        return report, []
    if not all(isinstance(v, str) and v.strip() for v in (source_id, corpus_id)):
        raise ValueError('reach requires an explicit source and corpus together')
    report['selection'] = dict(source_id=source_id, corpus_id=corpus_id)
    try:
        adapter = load_installed_adapter(studio_root, source_id)
    except FileNotFoundError:
        report['status'] = 'unconfigured'
        return report, []
    except (OSError, ValueError, TypeError, KeyError):
        report['status'] = 'configuration_error'
        return report, []
    if adapter is None:
        report['status'] = 'source_not_configured'
        return report, []
    result = adapter.retrieve(ReachRequest(request_id, query, source_id, corpus_id, principal))
    blocks = [{**hit, 'permission_context': result['permission_context'],
               'live_source_acl_freshness': result['live_source_acl_freshness']}
              for hit in result['hits']]
    report.update(status=result['status'], results=[result], candidate_count=len(blocks))
    return report, blocks


if __name__ == '__main__' and len(sys.argv) == 4 and sys.argv[1] == '--extract':
    try:
        max_bytes = int(sys.argv[3])
        raw = sys.stdin.buffer.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise _ReachFailure('byte_limit')
        text = _extract_bytes(raw, sys.argv[2], max_bytes)
        if len(text.encode('utf-8')) > max_bytes:
            raise _ReachFailure('byte_limit')
        output = dict(status='ok', text=text)
    except _ReachFailure as exc:
        output = dict(status=str(exc))
    except Exception:
        output = dict(status='extraction_error')
    print(json.dumps(output))
