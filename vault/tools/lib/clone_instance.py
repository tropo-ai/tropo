"""clone_instance: this machine's clone id, and the only home of it.

Moved here from lib/event_identity.py by dev-spec f0159d2e3913, unchanged in
behavior. event_identity re-exports both names, so every existing caller keeps
working. The tool-call log imports THIS module instead, because importing
event_identity costs 16 to 24 ms and the whole per-call budget is 20 ms (AC9).

One machine id, several users: the event streams, the studio-ops log shards and
the tool-call log all name a machine by this value. A second scheme would give
the Studio two answers to "which machine am I?".
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

WRITER_INSTANCE_REL = Path(".tropo-studio") / "event-writer-instance.json"
_INSTANCE_RE = re.compile(r"^[0-9a-f]{16}$")


def _write_json_exclusive(path: Path, data: dict) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, separators=(",", ":"))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True


def read_clone_instance_uid(vault_root: Path):
    """The clone id when it exists and is valid, else None. This function only reads;
    it never creates or repairs the id. Whether an absent id is created is the
    caller's decision: on a live call with no id, the tool-call log's machine_id
    creates one through load_or_create_clone_instance_uid, as the event system does
    (a test run under a redirected root uses the folder `redirected` instead), and an
    id that is present but invalid is never regenerated or repaired by the log."""
    try:
        value = str(json.loads((Path(vault_root) / WRITER_INSTANCE_REL).read_text())
                    .get("writer_instance_seed", ""))
    except (OSError, ValueError, AttributeError):
        return None
    return value if _INSTANCE_RE.fullmatch(value) else None


def load_or_create_clone_instance_uid(vault_root: Path) -> str:
    """Return a machine-local clone nonce; never committed or synced."""
    path = vault_root / WRITER_INSTANCE_REL
    for _ in range(4):
        if path.is_file():
            try:
                value = str(json.loads(path.read_text()).get("writer_instance_seed", ""))
                if _INSTANCE_RE.fullmatch(value):
                    return value
            except Exception:
                pass
        import secrets  # only on first creation: it costs about 10 ms to import
        candidate = secrets.token_hex(8)
        if _write_json_exclusive(path, {"writer_instance_seed": candidate}):
            return candidate
    raise RuntimeError(f"could not establish clone-local writer identity at {path}")
