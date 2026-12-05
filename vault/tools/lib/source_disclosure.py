"""Whole-source refusal for protected structured references (approved option 1).

The indexer's own metadata cuts, list reader and edge iterator define references.
This module does not redact lines, alter coordinates, or create a second viewer policy.
"""
from pathlib import Path
import os
import yaml

from lib import governed_path
from lib.original_access import _indexer, _not_to_open, _universal, index_rows

DECLINED_MESSAGE = "this source cannot be shown or cited for this viewer"


class SourceDisclosure:
    def __init__(self, root, visible, rows=None):
        self.root = Path(root)
        self.visible = visible
        self._rows_source = rows

    def _current(self):
        rows = self._rows_source() if callable(self._rows_source) else self._rows_source
        if rows is None:
            rows = index_rows(self.root)
        return set(rows) if isinstance(rows, dict) else {
            row['uid'] for row in rows if isinstance(row.get('uid'), str)}

    def declined(self, path):
        """No owner, reference, path or parser detail escapes this boolean decision."""
        if path is None:
            return False
        path = Path(path)
        if path.suffix.lower() not in {'.md', '.markdown', '.txt', '.rst', '.py', '.json'}:
            return False
        try:
            status = os.stat(path)
            if _not_to_open(status) is not None:
                return False  # existing source/placeholder guards decide availability
            with path.open('rb') as handle:
                raw = handle.read(3)
                if raw != b'---' and path.suffix.lower() not in {'.py', '.json'}:
                    return False
                raw += handle.read()
            indexer = _indexer(self.root)
            if indexer is None:
                return True
            canonical = indexer._parser_canonical_derivation_bytes(path, raw).decode('utf-8', errors='replace')
            cuts = [indexer.split_frontmatter(canonical)]
            if path.suffix.lower() == '.py':
                cuts.append(indexer.split_py_docstring_frontmatter(_universal(raw)))
            elif path.suffix.lower() == '.json':
                cuts.append(indexer.split_json_tropo_metadata(_universal(raw)))
            targets = set()
            for front in cuts:
                if front is None:
                    continue
                # Match the index's scalar/list reader and its structured relation reader.
                record = {key: indexer.get_list(front, key) or indexer.get_scalar(front, key) or []
                          for key in indexer._EDGE_FIELDS}
                decoded = indexer._yaml_safe_load(front)
                if isinstance(decoded, dict):
                    for key in ('relations', 'relationships'):
                        if key in decoded:
                            record[key] = decoded[key]
                targets.update(target for _, target in indexer.iter_record_edges(record)
                               if governed_path.is_governed_uid_shape(target))
            if not targets:
                return False
            current = self._current()
            return not targets <= current or not targets <= self.visible(targets)
        except (OSError, ValueError, TypeError, yaml.YAMLError):
            return True


def for_viewer(root, projection, viewer):
    def visible(uids):
        result = projection.filter_visible_uids(tuple(uids), viewer)
        return set(result.value) if result.ok else set()
    return SourceDisclosure(root, visible)
