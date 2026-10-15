"""One reader of an mcp-tool's JSON frontmatter: the top-level "tropo_metadata" object.

WHY THIS FILE EXISTS. tool.capsule (d5e1b4a3) §2.5 lays an mcp-tool out as a JSON file whose
governed frontmatter is a top-level "tropo_metadata" object. tropo-rebuild-index.py read it
with its own split_json_tropo_metadata, and the ERM family loaders (lib/person_checks.py,
lib/company_checks.py, lib/interaction_checks.py) need the same reading of the same file to
say whether a cited uid is a record. Two copies of one reader drift apart silently, so the
function moved here unchanged (Argus A210, ruling R8): the indexer and the loaders call this
one. Standard library only, so any tool may load it.

ONE PARSE, TWO REPRESENTATIONS (ruling R8b). parse_tropo_metadata is the one parse: the
loaders take its object as is. split_json_tropo_metadata is built on it and keeps the
indexer's minimal-YAML text byte for byte; that text is lossy (a value holding ": " or
starting with "*" or "[" is not YAML a reader can take back), so nothing reads it as YAML.
"""
from __future__ import annotations

import json
from typing import Optional

__all__ = ["parse_tropo_metadata", "split_json_tropo_metadata"]


def parse_tropo_metadata(text: str) -> Optional[dict]:
    """The top-level "tropo_metadata" object of a JSON tool file, as parsed, or None.

    None when the text is not JSON, is not an object, has no tropo_metadata, holds one that
    is not an object, or holds one in which no field has a value: the indexer's serialization
    of that is empty, so it writes no row, and no reader may find a record there either.
    """
    try:
        obj = json.loads(text)
        meta = obj.get('tropo_metadata')
    except Exception:
        return None
    if not isinstance(meta, dict) or all(value is None for value in meta.values()):
        return None
    return meta


def split_json_tropo_metadata(text: str) -> Optional[str]:
    """Extract YAML-serializable frontmatter from a JSON tool file's tropo_metadata field.

    Per tool.capsule v1.6 §2.5: mcp-tool files are JSON with a top-level
    "tropo_metadata" object carrying capsule-required frontmatter fields.
    Returns the tropo_metadata dict serialized as YAML-style string, or None.
    """
    meta = parse_tropo_metadata(text)
    if meta is None:
        return None
    try:
        # Serialize as minimal YAML (one field per line; scalars only at top level)
        lines: list[str] = []
        for k, v in meta.items():
            if isinstance(v, list):
                lines.append(f'{k}:')
                for item in v:
                    lines.append(f'  - {item}')
            elif isinstance(v, bool):
                lines.append(f'{k}: {"true" if v else "false"}')
            elif v is None:
                pass
            else:
                lines.append(f'{k}: {v}')
        return '\n'.join(lines) if lines else None
    except Exception:
        return None
